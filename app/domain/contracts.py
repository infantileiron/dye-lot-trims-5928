PROFILE = {"title": "缝湾返修·成衣拉链头配色放料", "summary": "缝湾返修的 9 人服装售后队为褪色夹克换拉链头。料号相同可能是不同牙道，近色料来自不同批且验色封存会立刻改变可领量。交接单按原齿型、颜色和同一合格染号选择整单。",
           "direction": "服装拉链头替代检索与染号放料围栏", "object": "成衣返修工单的拉链头牙道、色测与染批实存卷",
           "outcome": "可同色交付、含具体染号和卷号拆分的拉头放料条",
           "workflow": ["08:00 导出 20 件夹克的齿型与洗后色测。", "08:15 输入 5C 级牙道和灰蓝样片。",
                        "08:25 比较可由同一染次凑全的拉头卷。", "08:40 按卷明细拆分用量并打开签领。",
                        "09:10 品控将 D9 整染次锁定。", "09:15 检索只显示新染次，并标记受影响签领。"]}
BASE = {"kind": "reel", "channel": "5C", "hand": "left", "color": [48, -3, -11], "state": "clear",
        "name": "Slate zipper pull", "keywords": ["slate", "zipper", "pull"], "revision": 1}
RECORDS = [
    {**BASE, "id": "RL-411", "lot": "D9", "qty": 14}, {**BASE, "id": "RL-412", "lot": "D9", "qty": 10},
    {**BASE, "id": "RL-421", "lot": "D8", "qty": 25, "color": [49, -3, -12]},
    {**BASE, "id": "RL-425", "lot": "D7", "qty": 35, "hand": "right"},
    {**BASE, "id": "RL-431", "lot": "D6", "qty": 40, "color": [59, -3, -6]},
    {"id": "PK-091", "kind": "pull", "state": "open", "lot": "D9", "revision": 1, "allocation": {"RL-411": 2}},
]
POLICY = {"channels": ["5C", "5M", "3C"], "max_delta": 6, "allocation_reels_max": 6}
OTHER_POLICY = {**POLICY, "max_delta": 5}
MAIN = {"text": "slate pull", "channel": "5C", "hand": "left", "color": [48, -3, -11], "quantity": 20}
DEMOS = [(MAIN, "RL-411"), ({**MAIN, "quantity": 24}, "RL-421"),
         ({**MAIN, "hand": "right"}, "RL-425"), ({**MAIN, "color": [70, 15, 10]}, None)]
COMMANDS = {"book_pull": "重算同一染批并以数据库内新签领锁定卷数。",
            "lock_dye_lot": "隔离品控染次并把未取用签领转入复核。"}
PUBLISHER_COMMANDS = {"lock_dye_lot"}
