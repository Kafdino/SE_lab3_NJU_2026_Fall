# 酒店预订系统

在本目录（`code`）运行以下命令。首次运行会在 `instance/hotel.db` 建立本地演示库，生成两家酒店、五个房型和未来 90 天的供给。以后启动会保留已保存的数据。

```powershell
python -m pip install -r requirements.txt
python run.py --desktop
```

Windows 使用 Edge 独立窗口。仅启动服务可运行 `python run.py`，浏览器访问 <http://127.0.0.1:5050>。按 Ctrl+C 关闭服务。可用 `--db` 选择另一份数据库，用 `--port` 指定端口。

| 演示账号 | 可用功能 |
|---|---|
| guest、guest2 | 查询、创建、修改或取消自己的订单 |
| staff | 云水行馆的订单、房型、库存、停业、统计和日志 |
| staff2 | 秦淮客舍的同类业务 |
| admin | 酒店、账号和全平台操作日志 |

这五个本地演示账号的初始密码均为 `HotelDemo123`。

## 主要代码功能

`hotel/booking.py` 管理订单状态、逐晚占用和价格快照。`hotel/catalog.py` 为查询和下单提供房态与价格核验。`hotel/db.py` 统一处理请求事务，使订单、库存、日志一起提交或回滚。`hotel/operations.py` 和 `hotel/manage.py` 分别处理酒店和平台管理。界面位于 `templates/`，通过服务端渲染。
