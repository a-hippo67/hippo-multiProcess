// MPS 基础语法回归: 动态类型 / 弱转换 / 控制流 / 函数 / 数组 / 对象
print("hello mps");
var a = 5;
var b = "10";
print(a + num(b));           // 15
print("n=" + a);             // n=5
print(1 == "1");             // true  (弱相等)
print(1 === "1");            // false (严格相等)
print([1,2,3].join("-"));    // 1-2-3
print(2 + "x");              // 2x
print("3" * "4");            // 12

function add(x, y) { return x + y; }
print(add(2, 3));            // 5

var sq = x => x * x;
print(sq(6));                // 36

var obj = { name: "gcx", age: 20, tags: ["a", "b"] };
print(obj.name, obj["age"], keys(obj).length);   // gcx 20 3
obj.age = 21;
obj["city"] = "hz";
print(obj.age, obj.city);    // 21 hz

var i = 0;
var s = 0;
while (i < 5) { s += i; i = i + 1; }
print(s);                    // 10

for (var j = 0; j < 3; j = j + 1) { print("j" + j); }
for (var k in obj) { print("key:" + k); }

if (a > 3) { print("big"); } else { print("small"); }   // big

var arr = [10, 20, 30];
arr[3] = 40;
arr.push(50);
print(arr.length, arr[4], arr.indexOf(30));   // 5 50 2

print(type(1), type("x"), type(true), type(obj), type(add), type(undefined));
print(len("abc"), len([1,2,3,4]));
print(str(3.5) + "!");
print(to_json({a: 1, b: [1, 2]}));
print(from_json("[1,2,3]")[1]);     // 2
print(rand(10) >= 0 && rand(10) < 10);  // true
print(typeof 42, typeof "hi");      // number string

function counter() {
    var n = 0;
    return function () { n = n + 1; return n; };
}
var c = counter();
c(); c();
print(c());    // 3 (闭包)

// 递归
function fact(n) { if (n <= 1) return 1; return n * fact(n - 1); }
print(fact(6));   // 720

// 三元 / 逻辑短路
var t = a > 0 ? "pos" : "neg";
print(t, false && print("should not print"), true || print("no"));

print("done-basic");
