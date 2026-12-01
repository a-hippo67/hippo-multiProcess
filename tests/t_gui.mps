// MPS GUI 回归 (窗口会短暂弹出后自动关闭)
var win = gui.window("MPS Test", 320, 200);
var lab = gui.label(win, "counter", 20, 20);
var inp = gui.input(win, 20, 60, 150);
var btn = gui.button(win, "ok", 20, 100, function () {
    lab.set("clicked " + inp.get());
});
var ta = gui.textarea(win, 170, 60, 15, 3);
ta.set("line1");

inp.set("42");
gui.update();
print("input=" + inp.get());
print("textarea=" + ta.get());
print("label=" + lab.get());
print("GUI OK");
win.close();
