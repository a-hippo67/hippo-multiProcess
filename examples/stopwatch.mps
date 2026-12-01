// MPS Demo: GUI 窗口 + 独立进程秒表
// 子进程每秒通过管道发一个计数, 主进程 GUI 实时显示
var win = gui.window("MPS 秒表", 300, 170);
var title = gui.label(win, "子进程计时中...", 24, 26);
var cnt = gui.label(win, "0", 24, 56);
var stop = gui.button(win, "停止", 24, 100, function () {
    title.set("已停止");
    exit();
});

// 注册回调: 管道一有新消息就刷新界面
pipe.def("tick", function (m) {
    cnt.set(str(m) + " 秒");
});

// 拉起子进程: 独立运行, 每秒向 tick 管道发一个数
newp("var n = 0; while (true) { n = n + 1; pipe.send('tick', n); sleep(1); }", "tick");

gui.run();   // 进 GUI 事件循环, 管道回调由主循环自动派发
