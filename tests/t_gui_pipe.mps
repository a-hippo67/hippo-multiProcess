// GUI 事件循环期间的管道回调派发测试
var got = "";
var lab = gui.label(gui.window("Pipe+GUI", 240, 120), "waiting", 20, 30);
pipe.def("gchan", function (m) {
    got = str(m);
    lab.set("got " + got);
});
newp("sleep(0.2); pipe.send('gchan', 'hello-from-child'); exit();", "gchan");
// 手动驱动事件循环, 直到收到消息(不调用 gui.run)
var waited = 0;
while (got == "" && waited < 50) {
    gui.update();
    sleep(0.1);
    waited = waited + 1;
}
print("received=" + got);
print("done-gui-pipe");
exit();
