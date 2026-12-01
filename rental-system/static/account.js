import { api, byId, esc, field, openDialog } from "./ui.js";

const avatarLabels = {
  initial: "姓名首字", blue: "蓝色", forest: "绿色", ink: "深蓝", amber: "琥珀",
  plum: "淡紫", slate: "浅灰", custom: "上传图片",
};

function avatarMarkup(key, user) {
  if (key === "custom" && user.has_custom_avatar) {
    return `<img class="avatar" src="/api/account/avatar?v=${user.avatar_revision}" alt="">`;
  }
  const initial = key === "custom" ? "＋" : user.display_name[0];
  return `<span class="avatar avatar-${esc(key)}" aria-hidden="true">${esc(initial)}</span>`;
}

export function renderAccount(user) {
  byId("account-name").textContent = user.display_name;
  byId("account-role").textContent = user.role_name;
  byId("avatar").innerHTML = avatarMarkup(user.avatar_key, user);
}

export function passwordDialog(onChanged) {
  const password = { type: "password", limit: 256 };
  openDialog("修改密码", `<div class="form-stack">${field("current_password", "当前密码", {
    ...password, limit: 1024, autocomplete: "current-password",
  })}${field("new_password", "新密码", password)}${field("confirm_password", "确认新密码", password)}
  <p class="muted">新密码需为 8 至 256 个字符。保存后请用新密码重新登录。</p></div>`, {
    label: "保存密码",
    submit: async data => {
      if (data.new_password.length < 8) throw new Error("新密码至少需要 8 个字符");
      if (data.new_password !== data.confirm_password) throw new Error("两次输入的新密码不一致");
      const result = await api("/account/password", { method: "POST", data });
      onChanged(result.message);
      return false;
    },
  });
}

export function avatarDialog(user, onChanged) {
  const choices = Object.entries(avatarLabels).map(([key, label]) =>
    `<label><input type="radio" name="avatar" value="${esc(key)}"${key === user.avatar_key ? " checked" : ""}>
      ${avatarMarkup(key, user)}<span>${esc(label)}</span></label>`).join("");
  openDialog("更换头像", `<fieldset class="avatar-options"><legend>选择头像</legend>${choices}</fieldset>
    <label class="avatar-upload" id="avatar-upload">头像图片（JPG、PNG 或 WebP，最大 2 MB）
      <input type="file" name="image" accept="image/jpeg,image/png,image/webp">
    </label>`, {
    label: "保存头像",
    opened: (root, form) => {
      const upload = root.querySelector("#avatar-upload");
      const update = () => {
        const custom = form.elements.avatar.value === "custom";
        upload.hidden = !custom;
        upload.querySelector("input").required = custom && !user.has_custom_avatar;
      };
      form.querySelectorAll('[name="avatar"]').forEach(choice => choice.addEventListener("change", update));
      update();
      form.querySelector('[name="avatar"]:checked')?.focus();
    },
    submit: async (_, form) => {
      const data = new FormData(form);
      if (data.get("avatar") !== "custom" || !data.get("image")?.size) data.delete("image");
      if (data.get("image")?.size > 2_000_000) throw new Error("请选择 2 MB 以内的头像图片");
      const result = await api("/account/avatar", { method: "POST", data });
      onChanged(result.user);
      return result.message;
    },
  });
}
