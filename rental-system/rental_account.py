from hmac import compare_digest
from io import BytesIO

from PIL import Image, ImageOps
from werkzeug.security import check_password_hash, generate_password_hash

from rental_core import audit, choice, lookup
from rental_db import Problem


AVATARS = {"initial", "blue", "forest", "ink", "amber", "plum", "slate", "custom"}
MAX_AVATAR_BYTES = 2_000_000


def get_account(cursor, key, *, by_username=False):
    field = "u.username" if by_username else "u.id"
    cursor.execute(f"""
        SELECT u.id,u.username,u.display_name,u.role,u.password_hash,u.mysql_login,
               e.id AS employee_id,COALESCE(p.avatar_key,'initial') AS avatar_key,
               COALESCE(p.avatar_revision,0) AS avatar_revision,
               p.avatar_png IS NOT NULL AS has_custom_avatar
        FROM users u LEFT JOIN user_profiles p ON p.user_id=u.id
        LEFT JOIN employees e ON e.user_id=u.id
        WHERE {field}=%s AND u.active AND (e.id IS NULL OR e.status<>'departed')
        """, (key,))
    return cursor.fetchone()


def valid_password(value, minimum, maximum):
    if not isinstance(value, str) or not minimum <= len(value) <= maximum:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def matches_password(user, password, mysql_password):
    if user["password_hash"]:
        return check_password_hash(user["password_hash"], password)
    return bool(user["mysql_login"]) and compare_digest(password.encode(), mysql_password.encode())


def change_password(cursor, actor, data, mysql_password):
    current, new = data.get("current_password"), data.get("new_password")
    if not valid_password(current, 1, 1024):
        raise Problem("请输入当前密码")
    if not valid_password(new, 8, 256):
        raise Problem("新密码应为 8 至 256 个字符")
    if new != data.get("confirm_password"):
        raise Problem("两次输入的新密码不一致")
    user = lookup(cursor, "users", actor["id"], "账号", lock=True)
    if not matches_password(user, current, mysql_password):
        raise Problem("当前密码不正确")
    if new == current:
        raise Problem("新密码应与当前密码不同")
    cursor.execute("UPDATE users SET password_hash=%s WHERE id=%s", (generate_password_hash(new), user["id"]))
    audit(cursor, actor, "修改登录密码", "system", user["id"])


def read_avatar(upload):
    raw = upload.stream.read(MAX_AVATAR_BYTES + 1)
    if not raw or len(raw) > MAX_AVATAR_BYTES:
        raise Problem("请选择 2 MB 以内的头像图片")
    try:
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as source:
            if max(source.size) > 4096:
                raise Problem("头像宽高应在 4096 像素以内")
            image = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGBA"), (192, 192))
            image.info.clear()
            with BytesIO() as buffer:
                image.save(buffer, format="PNG")
                return buffer.getvalue()
    except (Image.DecompressionBombError, OSError, ValueError) as exc:
        raise Problem("请选择有效的 JPG、PNG 或 WebP 图片") from exc


def save_avatar(cursor, actor, avatar, upload):
    avatar = choice(avatar, AVATARS, "头像")
    image = read_avatar(upload) if avatar == "custom" and upload else None
    lookup(cursor, "users", actor["id"], "账号", lock=True)
    if avatar == "custom" and image is None and not get_account(cursor, actor["id"])["has_custom_avatar"]:
        raise Problem("请先选择要上传的头像图片")
    cursor.execute("""
        INSERT INTO user_profiles (user_id,avatar_key,avatar_png,avatar_revision) VALUES (%s,%s,%s,%s)
        ON DUPLICATE KEY UPDATE avatar_key=%s,avatar_png=COALESCE(%s,avatar_png),avatar_revision=avatar_revision+%s
        """, (actor["id"], avatar, image, int(image is not None), avatar, image, int(image is not None)))
    audit(cursor, actor, "更新账号头像", "system", actor["id"])
    return get_account(cursor, actor["id"])
