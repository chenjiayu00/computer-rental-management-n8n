# 电脑租赁管理系统

## 本机启动

双击 `启动电脑租赁管理系统.cmd`，再打开 [电脑租赁管理系统](http://127.0.0.1:5001/)。管理员首次登录沿用 MySQL 账号和密码。可从右上角账号菜单选择预设头像、上传图片、修改登录密码或退出。

系统使用 Flask、Waitress 和 MySQL 8.0，单独使用 `computer_rental` 数据库。首次启动会提示输入 MySQL 密码并创建数据表，也可运行 `setup_rental.py` 手动初始化。应用密码修改后使用新密码登录。如果 MySQL 本身更换了密码，管理员可在登录页输入新的 MySQL 密码更新连接。连接配置由 Windows 当前用户加密保存。基础建表定义见 `schema.sql`，增量升级见 `rental_migrations.py`。

## Axure 交互原型

用 Axure RP 10 打开 `电脑租赁管理系统_交互原型_V1.1.rp` 后按 F5 预览。演示密码为 `demo1234`。可用左侧菜单浏览各模块，通过员工档案查看关联订单和售后工单。

## 日常操作

1. 在「设备管理」录入型号和单台资产，也可打开「批量入库」下载 CSV 模板或粘贴含表头的表格数据。每批最多 500 台，型号编码须匹配已启用的型号，资产编号和 SN 须唯一。确认后可在批次记录查看对应设备。在「客户管理」维护客户，停用客户的历史订单仍可查询。
2. 在「租赁管理」新建并审核订单，到「交付管理」为整单分配设备、登记出库和签收。签收当天起算租期。
3. 在「续退租管理」筛选 7 天内到期或逾期订单。续租生成新增租金账单。整单归还需登记收货，逐台核验外观、硬件、配件和数据清理。
4. 在「售后管理」登记远程支持或现场维修，受理、处理并确认关闭工单。「财务管理」提供人工收款、押金扣减和退款登记。押金单独核算，实收租金用于营收统计。
5. 在「员工管理」维护工号、姓名、职位和工作状态。订单可选经办员工，受理售后工单时选择在岗员工。登录账号在「系统管理 → 用户管理」创建，再到员工档案关联。离职员工的已关联业务可继续查询。

## 初始资料

系统预填 6 款设备型号、18 台演示资产、5 份虚构客户和 4 份员工演示档案。演示资产 SN 与演示员工工号均带 `DEMO-` 前缀。设备月租与押金是可编辑的示例值。

设备规格参考 [联想 ThinkPad](https://psref.lenovo.com/product/ThinkPad/ThinkPad_T14_Gen_5_Intel)、[联想 ThinkCentre](https://psref.lenovo.com/product/ThinkCentre_M70q_Gen_5)、[戴尔 Latitude](https://www.dell.com/en-us/shop/laptops/spd/latitude5450)、[戴尔 OptiPlex](https://www.dell.com/support/kbdoc/en-bo/000223397/dell-optiplex-micro-7020-desktop-system-guide)、[惠普 EliteBook](https://h20195.www2.hp.com/v2/GetDocument.aspx?docname=c09012021)和 [Apple MacBook Air](https://www.apple.com.cn/shop/product/fw0w3ch/a)。示例价格参考 [易点云电脑租赁目录](https://www.edianyun.com/toProductList)。
