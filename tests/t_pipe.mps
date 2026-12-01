// MPS 多进程 + 管道回归
// 父进程注册回调, 子进程通过管道发消息回来
pipe.def("chan", function (m) {
    print("P got: " + to_json(m));
});

newp("pipe.send('chan', {n: 42, msg: 'hi'}); sleep(0.15); pipe.send('chan', 'second'); exit();", "chan");

print("parent started");
sleep(1);
print("last=" + to_json(pipe.get("chan")));

// 多个进程写同一条管道
newp("pipe.send('multi', 'from-a'); exit();", "multi");
newp("pipe.send('multi', 'from-b'); exit();", "multi");
sleep(0.8);
print("multi-last=" + to_json(pipe.get("multi")));

print("done-pipe");
exit();
