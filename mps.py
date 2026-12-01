#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MPS — Multiple Process Script (.mps)
解释型、动态类型、弱格式、JS 风格语法的多进程脚本语言。

用法:
    python mps.py <script.mps>

核心能力:
    newp("source code", "pipe name")   -- 以新进程运行一段代码, 并创建/使用一个管道
    pipe.send("pipe name", value)      -- 向管道发送任意可序列化数据
    pipe.def("pipe name", function)    -- 注册回调: 管道一来新消息就调用该函数
    pipe.get("pipe name")              -- 取管道最后一个内容(无则 undefined)
    gui.window/label/button/input/textarea/checkbox/run/update/alert...
"""
import sys, os, re, json, math, time, uuid, queue, random
import threading, subprocess, tempfile, shutil, atexit

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

sys.setrecursionlimit(20000)

# ==================== 值与异常 ====================
class Undefined:
    def __repr__(self): return "undefined"
UNDEF = Undefined()

class MpsError(Exception):
    def __init__(self, msg, line=None):
        super().__init__(msg); self.msg = msg; self.line = line

class BreakEx(Exception): pass
class ContinueEx(Exception): pass
class ReturnEx(Exception):
    def __init__(self, value): self.value = value
class ExitEx(Exception): pass

class Closure:
    __slots__ = ("params", "body", "env", "name")
    def __init__(self, params, body, env, name=""):
        self.params = params; self.body = body; self.env = env; self.name = name

class NativeFn:
    __slots__ = ("fn", "name")
    def __init__(self, fn, name=""):
        self.fn = fn; self.name = name   # fn(args:list, interp)

    def call(self, args, interp):
        try:
            return self.fn(args, interp)
        except TypeError:
            # 兼容只收 args 的单参实现
            return self.fn(args)

# ==================== 类型转换 ====================
def num_str(x):
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, int):
        return str(x)
    if math.isnan(x): return "NaN"
    if math.isinf(x): return "Infinity" if x > 0 else "-Infinity"
    if x == int(x) and abs(x) < 1e16:
        return str(int(x))
    return repr(x)

def type_name(v):
    if isinstance(v, bool): return "boolean"
    if isinstance(v, (int, float)): return "number"
    if isinstance(v, str): return "string"
    if v is None: return "null"
    if v is UNDEF: return "undefined"
    if isinstance(v, (Closure, NativeFn)): return "function"
    if isinstance(v, list): return "array"
    return "object"

def to_number(v):
    if isinstance(v, bool): return 1 if v else 0
    if isinstance(v, (int, float)): return v
    if v is None: return 0
    if v is UNDEF: return float("nan")
    if isinstance(v, str):
        s = v.strip()
        if s == "": return 0
        try: return int(s)
        except ValueError:
            try: return float(s)
            except ValueError: return float("nan")
    return float("nan")

def truthy(v):
    if isinstance(v, bool): return v
    if isinstance(v, (int, float)):
        if isinstance(v, float) and math.isnan(v): return False
        return v != 0
    if isinstance(v, str): return v != ""
    if v is None or v is UNDEF: return False
    return True

def _dunder(k):
    return isinstance(k, str) and k.startswith("__")

def compact_json(v):
    return json.dumps(mps_to_json(v), ensure_ascii=False, separators=(",", ":"))

def to_display(v):
    """转给人看的字符串(print / 字符串拼接)。"""
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, (int, float)): return num_str(v)
    if isinstance(v, str): return v
    if v is None: return "null"
    if v is UNDEF: return "undefined"
    if isinstance(v, Closure): return "function %s(...) { ... }" % v.name
    if isinstance(v, NativeFn): return "function %s(...) { [native] }" % v.name
    if isinstance(v, (list, dict)): return compact_json(v)
    return str(v)

def mps_to_json(v):
    if isinstance(v, bool): return v
    if isinstance(v, int): return v
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v): return None
        return v
    if isinstance(v, str): return v
    if v is None or v is UNDEF: return None
    if isinstance(v, list): return [mps_to_json(x) for x in v]
    if isinstance(v, dict):
        return {to_display(k): mps_to_json(val) for k, val in v.items() if not _dunder(k)}
    raise MpsError("管道/JSON 只能传基础数据(数字/字符串/布尔/null/数组/对象)，不能传函数")

def json_to_mps(v):
    if v is None: return UNDEF
    if isinstance(v, bool): return v
    if isinstance(v, (int, float, str)): return v
    if isinstance(v, list): return [json_to_mps(x) for x in v]
    if isinstance(v, dict): return {k: json_to_mps(x) for k, x in v.items()}
    return UNDEF

# ==================== JS 风格运算 ====================
def js_add(a, b):
    if isinstance(a, str) or isinstance(b, str):
        return to_display(a) + to_display(b)
    x, y = to_number(a), to_number(b)
    if math.isnan(x) or math.isnan(y): return float("nan")
    return x + y

def js_div(x, y):
    if y == 0:
        if x == 0: return float("nan")
        return float("inf") if (x > 0) == (not (isinstance(y, float) and math.copysign(1, y) < 0)) else float("-inf")
    return x / y

def js_mod(x, y):
    if y == 0: return float("nan")
    return math.fmod(x, y)

def loose_eq(a, b):
    if isinstance(a, bool): a = 1 if a else 0
    if isinstance(b, bool): b = 1 if b else 0
    a_null = a is None or a is UNDEF
    b_null = b is None or b is UNDEF
    if a_null or b_null: return a_null and b_null
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) or math.isnan(b): return False
        return a == b
    if isinstance(a, str) and isinstance(b, str): return a == b
    if isinstance(a, str) and isinstance(b, (int, float)):
        x = to_number(a)
        return (not math.isnan(x)) and x == b
    if isinstance(b, str) and isinstance(a, (int, float)):
        x = to_number(b)
        return (not math.isnan(x)) and a == x
    return a is b

def strict_eq(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if math.isnan(a) or math.isnan(b): return False
        return a == b
    if isinstance(a, str) and isinstance(b, str): return a == b
    if a is None and b is None: return True
    if a is UNDEF and b is UNDEF: return True
    return a is b

def binop(op, a, b, line=None):
    if op == "+": return js_add(a, b)
    if op == "-":
        x, y = to_number(a), to_number(b)
        return x - y
    if op == "*":
        x, y = to_number(a), to_number(b)
        return x * y
    if op == "/": return js_div(to_number(a), to_number(b))
    if op == "%": return js_mod(to_number(a), to_number(b))
    if op in ("<", ">", "<=", ">="):
        if isinstance(a, str) and isinstance(b, str):
            if op == "<": return a < b
            if op == ">": return a > b
            if op == "<=": return a <= b
            return a >= b
        x, y = to_number(a), to_number(b)
        if math.isnan(x) or math.isnan(y): return False
        if op == "<": return x < y
        if op == ">": return x > y
        if op == "<=": return x <= y
        return x >= y
    if op == "==": return loose_eq(a, b)
    if op == "!=": return not loose_eq(a, b)
    if op == "===": return strict_eq(a, b)
    if op == "!==": return not strict_eq(a, b)
    raise MpsError("未知运算符 %s" % op, line)

# ==================== 词法分析 ====================
OPS3 = ("===", "!==")
OPS2 = ("==", "!=", "<=", ">=", "&&", "||", "++", "--",
        "+=", "-=", "*=", "/=", "%=", "=>")
OPS1 = "+-*/%<>=!(){}[],;:.?"

def tokenize(src):
    toks = []; i = 0; line = 1; n = len(src)
    while i < n:
        c = src[i]
        if c == "\n":
            toks.append(("NL", "\n", line)); line += 1; i += 1; continue
        if c in " \t\r":
            i += 1; continue
        if src.startswith("//", i):
            j = src.find("\n", i); i = n if j < 0 else j; continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            if j < 0: raise MpsError("块注释未闭合", line)
            line += src.count("\n", i, j); i = j + 2; continue
        if c.isdigit() or (c == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i
            while j < n and (src[j].isdigit() or src[j] == "."): j += 1
            text = src[i:j]
            toks.append(("NUM", float(text) if "." in text else int(text), line))
            i = j; continue
        if c in "\"'":
            q = c; i += 1; buf = []
            while i < n and src[i] != q:
                ch = src[i]
                if ch == "\n": raise MpsError("字符串未闭合(换行)", line)
                if ch == "\\":
                    i += 1
                    if i >= n: break
                    e = src[i]
                    if e == "n": buf.append("\n")
                    elif e == "t": buf.append("\t")
                    elif e == "r": buf.append("\r")
                    elif e == "\\": buf.append("\\")
                    elif e == "0": buf.append("\0")
                    elif e in "\"'": buf.append(e)
                    elif e == "u":
                        buf.append(chr(int(src[i+1:i+5], 16))); i += 4
                    else: buf.append(e)
                    i += 1
                else:
                    buf.append(ch); i += 1
            if i >= n: raise MpsError("字符串未闭合", line)
            i += 1
            toks.append(("STR", "".join(buf), line)); continue
        if c.isalpha() or c == "_" or c == "$":
            j = i
            while j < n and (src[j].isalnum() or src[j] in "_$"): j += 1
            toks.append(("ID", src[i:j], line)); i = j; continue
        matched = False
        for op in OPS3:
            if src.startswith(op, i):
                toks.append(("OP", op, line)); i += 3; matched = True; break
        if matched: continue
        for op in OPS2:
            if src.startswith(op, i):
                toks.append(("OP", op, line)); i += 2; matched = True; break
        if matched: continue
        if c in OPS1:
            toks.append(("OP", c, line)); i += 1; continue
        raise MpsError("无法识别的字符 %r" % c, line)
    toks.append(("EOF", "", line))
    return toks

# ==================== 语法分析 ====================
ASSIGN_OPS = ("=", "+=", "-=", "*=", "/=", "%=")

class Parser:
    def __init__(self, toks):
        self.toks = toks; self.p = 0

    def peek(self, k=0):
        return self.toks[min(self.p + k, len(self.toks) - 1)]

    def next(self):
        t = self.toks[self.p]; self.p += 1; return t

    def at(self, typ, val=None):
        t = self.peek()
        return t[0] == typ and (val is None or t[1] == val)

    def expect(self, typ, val=None):
        if not self.at(typ, val):
            raise MpsError("语法错误: 期望 %s, 实际 %r" % (val or typ, self.peek()[1]), self.peek()[2])
        return self.next()

    def skip_nl(self):
        while self.at("NL") or self.at("OP", ";"):
            self.next()

    def end_stmt(self):
        if self.at("OP", ";"):
            self.next()

    # ---------- 程序 ----------
    def parse_program(self):
        stmts = []
        while not self.at("EOF"):
            self.skip_nl()
            if self.at("EOF"): break
            stmts.append(self.parse_stmt())
        return stmts

    # ---------- 语句 ----------
    def parse_stmt(self):
        self.skip_nl()
        t = self.peek()
        typ, val, line = t
        if typ == "OP" and val == ";":
            self.next(); return ("empty", line)
        if typ == "OP" and val == "{":
            self.next()
            return ("block", self.parse_block_body(line), line)
        if typ == "ID":
            if val in ("var", "let", "const"):
                self.next(); node = self.parse_var_decl(line); self.end_stmt(); return node
            if val == "function" and self.peek(1)[0] == "ID" \
                    and self.peek(2)[0] == "OP" and self.peek(2)[1] == "(":
                self.next()
                name = self.next()[1]
                params = self.parse_params()
                body = self.parse_function_body()
                return ("funcdecl", name, params, body, line)
            if val == "if":
                return self.parse_if(line)
            if val == "while":
                return self.parse_while(line)
            if val == "for":
                return self.parse_for(line)
            if val == "return":
                self.next()
                if self.at("NL") or self.at("OP", ";") or self.at("OP", "}") or self.at("EOF"):
                    e = None
                else:
                    e = self.parse_expr()
                self.end_stmt(); return ("return", e, line)
            if val == "break":
                self.next(); self.end_stmt(); return ("break", line)
            if val == "continue":
                self.next(); self.end_stmt(); return ("continue", line)
        e = self.parse_expr()
        self.end_stmt()
        return ("exprstmt", e, line)

    def parse_block_body(self, line):
        stmts = []
        while True:
            self.skip_nl()
            if self.at("OP", "}"):
                self.next(); break
            if self.at("EOF"):
                raise MpsError("块未闭合: 缺少 }", line)
            stmts.append(self.parse_stmt())
        return stmts

    def parse_var_decl(self, line):
        decls = []
        while True:
            self.skip_nl()
            name = self.expect("ID")[1]
            e = None
            self.skip_nl()
            if self.at("OP", "="):
                self.next(); self.skip_nl(); e = self.parse_assign()
            decls.append((name, e))
            self.skip_nl()
            if self.at("OP", ","):
                self.next(); continue
            break
        return ("vardecl", decls, line)

    def parse_if(self, line):
        self.next()  # if
        self.skip_nl(); self.expect("OP", "("); self.skip_nl()
        cond = self.parse_expr()
        self.skip_nl(); self.expect("OP", ")")
        then_body = self.parse_stmt()
        else_body = None
        save = self.p
        while self.at("NL") or self.at("OP", ";"):
            self.next()
        if self.at("ID", "else"):
            self.next()
            else_body = self.parse_stmt()
        else:
            self.p = save
        return ("if", cond, then_body, else_body, line)

    def parse_while(self, line):
        self.next()  # while
        self.skip_nl(); self.expect("OP", "("); self.skip_nl()
        cond = self.parse_expr()
        self.skip_nl(); self.expect("OP", ")")
        body = self.parse_stmt()
        return ("while", cond, body, line)

    def parse_for(self, line):
        self.next()  # for
        self.skip_nl(); self.expect("OP", "("); self.skip_nl()
        init = None
        # for-in?
        if self.at("ID") and self.peek()[1] in ("var", "let", "const"):
            self.next()
            name = self.expect("ID")[1]
            self.skip_nl()
            if self.at("ID", "in"):
                self.next(); self.skip_nl()
                obj = self.parse_expr()
                self.skip_nl(); self.expect("OP", ")")
                body = self.parse_stmt()
                return ("forin", name, obj, body, line)
            e = None
            if self.at("OP", "="):
                self.next(); self.skip_nl(); e = self.parse_assign()
            init = ("vardecl", [(name, e)], line)
        elif self.at("OP", ";"):
            pass
        else:
            e = self.parse_expr()
            if self.at("ID", "in"):
                if e[0] != "ident":
                    raise MpsError("for-in 左侧必须是变量名", line)
                self.next(); self.skip_nl()
                obj = self.parse_expr()
                self.skip_nl(); self.expect("OP", ")")
                body = self.parse_stmt()
                return ("forin", e[1], obj, body, line)
            init = ("exprstmt", e, line)
        self.expect("OP", ";")
        cond = None
        if not self.at("OP", ";"):
            cond = self.parse_expr()
        self.expect("OP", ";")
        step = None
        if not self.at("OP", ")"):
            step = self.parse_expr()
        self.skip_nl(); self.expect("OP", ")")
        body = self.parse_stmt()
        return ("for", init, cond, step, body, line)

    # ---------- 表达式 ----------
    def parse_expr(self):
        return self.parse_assign()

    def parse_assign(self):
        # 单参数箭头函数: x => expr / x => { ... }
        if self.at("ID") and self.peek(1)[0] == "OP" and self.peek(1)[1] == "=>" \
                and self.peek()[1] not in ("true", "false", "null", "undefined",
                                           "function", "typeof"):
            line = self.peek()[2]
            name = self.next()[1]; self.next()  # id, =>
            self.skip_nl()
            if self.at("OP", "{"):
                self.next()
                body = self.parse_block_body(line)
            else:
                e = self.parse_assign()
                body = [("return", e, line)]
            return ("func", [name], body, "", line)
        left = self.parse_ternary()
        if self.at("OP") and self.peek()[1] in ASSIGN_OPS:
            line = self.peek()[2]
            if left[0] not in ("ident", "member", "index"):
                raise MpsError("赋值目标不合法", line)
            op = self.next()[1]
            self.skip_nl()
            right = self.parse_assign()
            return ("assign", op, left, right, line)
        return left

    def parse_ternary(self):
        c = self.parse_or()
        if self.at("OP", "?"):
            line = self.peek()[2]
            self.next(); self.skip_nl()
            a = self.parse_assign()
            self.skip_nl(); self.expect("OP", ":"); self.skip_nl()
            b = self.parse_assign()
            return ("cond", c, a, b, line)
        return c

    def _binop_level(self, ops, sub):
        l = sub()
        while True:
            if self.at("NL"):
                save = self.p
                while self.at("NL"): self.next()
                if not (self.at("OP") and self.peek()[1] in ops):
                    self.p = save; break
            elif not (self.at("OP") and self.peek()[1] in ops):
                break
            op = self.next()[1]; self.skip_nl()
            r = sub()
            l = ("binop", op, l, r, op and self.peek()[2])
        return l

    def parse_or(self):
        return self._binop_level(("||",), self.parse_and)

    def parse_and(self):
        return self._binop_level(("&&",), self.parse_eq)

    def parse_eq(self):
        return self._binop_level(("==", "!=", "===", "!=="), self.parse_rel)

    def parse_rel(self):
        return self._binop_level(("<", ">", "<=", ">="), self.parse_add)

    def parse_add(self):
        return self._binop_level(("+", "-"), self.parse_mul)

    def parse_mul(self):
        return self._binop_level(("*", "/", "%"), self.parse_unary)

    def parse_unary(self):
        t = self.peek()
        if t[0] == "OP" and t[1] in ("!", "-", "+"):
            self.next(); self.skip_nl()
            return ("unary", t[1], self.parse_unary(), t[2])
        if t[0] == "OP" and t[1] in ("++", "--"):
            self.next(); self.skip_nl()
            return ("update", t[1], self.parse_unary(), True, t[2])
        if t[0] == "ID" and t[1] == "typeof":
            self.next(); self.skip_nl()
            return ("unary", "typeof", self.parse_unary(), t[2])
        return self.parse_postfix()

    def parse_postfix(self):
        e = self.parse_primary()
        while True:
            if self.at("OP", "."):
                line = self.peek()[2]
                self.next()
                if not (self.at("ID") or self.at("NUM")):
                    raise MpsError("`.` 后应为属性名", line)
                name = str(self.next()[1])
                self.skip_nl()
                e = ("member", e, name, line)
            elif self.at("OP", "("):
                line = self.peek()[2]
                args = self.parse_args()
                e = ("call", e, args, line)
            elif self.at("OP", "["):
                line = self.peek()[2]
                self.next(); self.skip_nl()
                idx = self.parse_expr()
                self.skip_nl(); self.expect("OP", "]")
                self.skip_nl()
                e = ("index", e, idx, line)
            elif self.at("OP") and self.peek()[1] in ("++", "--"):
                line = self.peek()[2]
                op = self.next()[1]
                e = ("update", op, e, False, line)
            else:
                break
        return e

    def parse_args(self):
        line = self.peek()[2]
        self.expect("OP", "(")
        args = []
        self.skip_nl()
        if self.at("OP", ")"):
            self.next(); return args
        while True:
            self.skip_nl()
            args.append(self.parse_assign())
            self.skip_nl()
            if self.at("OP", ","):
                self.next(); continue
            if self.at("OP", ")"):
                self.next(); break
            raise MpsError("参数列表语法错误", line)
        return args

    def try_parse_arrow(self):
        # 当前是 '(' —— 尝试按 (a, b) => 解析, 失败则回退
        save = self.p
        self.next()  # (
        params = []
        self.skip_nl()
        if not self.at("OP", ")"):
            while True:
                self.skip_nl()
                if self.at("ID"):
                    params.append(self.next()[1])
                else:
                    self.p = save; return None
                self.skip_nl()
                if self.at("OP", ","):
                    self.next(); continue
                break
        self.skip_nl()
        if self.at("OP", ")"):
            self.next()
        else:
            self.p = save; return None
        if self.at("OP", "=>"):
            self.next()
            line = self.peek()[2]
            self.skip_nl()
            if self.at("OP", "{"):
                self.next()
                body = self.parse_block_body(line)
            else:
                e = self.parse_assign()
                body = [("return", e, line)]
            return ("func", params, body, "", line)
        self.p = save
        return None

    def parse_primary(self):
        self.skip_nl()
        t = self.peek()
        typ, val, line = t
        if typ == "NUM":
            self.next(); return ("num", val, line)
        if typ == "STR":
            self.next(); return ("str", val, line)
        if typ == "OP" and val == "(":
            arrow = self.try_parse_arrow()
            if arrow is not None: return arrow
            self.next(); self.skip_nl()
            e = self.parse_expr()
            self.skip_nl(); self.expect("OP", ")")
            return e
        if typ == "OP" and val == "[":
            self.next()
            items = []
            while True:
                self.skip_nl()
                if self.at("OP", "]"):
                    self.next(); break
                items.append(self.parse_assign())
                self.skip_nl()
                if self.at("OP", ","):
                    self.next(); continue
                if self.at("OP", "]"):
                    self.next(); break
                raise MpsError("数组字面量语法错误", line)
            return ("array", items, line)
        if typ == "OP" and val == "{":
            self.next()
            pairs = []
            while True:
                self.skip_nl()
                if self.at("OP", "}"):
                    self.next(); break
                if self.at("ID") or self.at("STR"):
                    key = str(self.next()[1])
                elif self.at("NUM"):
                    key = num_str(self.next()[1])
                else:
                    raise MpsError("对象字面量: 非法键", line)
                self.skip_nl()
                if self.at("OP", ":"):
                    self.next(); self.skip_nl()
                    v = self.parse_assign()
                else:
                    v = ("ident", key, line)   # 简写 {name}
                pairs.append((key, v))
                self.skip_nl()
                if self.at("OP", ","):
                    self.next(); continue
                if self.at("OP", "}"):
                    self.next(); break
                raise MpsError("对象字面量语法错误", line)
            return ("object", pairs, line)
        if typ == "ID":
            if val == "true":
                self.next(); return ("bool", True, line)
            if val == "false":
                self.next(); return ("bool", False, line)
            if val == "null":
                self.next(); return ("null", line)
            if val == "undefined":
                self.next(); return ("undef", line)
            if val == "function":
                self.next()
                name = ""
                if self.at("ID"): name = self.next()[1]
                params = self.parse_params()
                body = self.parse_function_body()
                return ("func", params, body, name, line)
            if self.peek(1)[0] == "OP" and self.peek(1)[1] == "=>":
                self.next(); self.next()  # id, =>
                self.skip_nl()
                if self.at("OP", "{"):
                    self.next()
                    body = self.parse_block_body(line)
                else:
                    e = self.parse_assign()
                    body = [("return", e, line)]
                return ("func", [val], body, "", line)
            self.next(); return ("ident", val, line)
        raise MpsError("语法错误: 意外的 %r" % (val if val else typ), line)

    def parse_params(self):
        self.expect("OP", "(")
        params = []
        self.skip_nl()
        if self.at("OP", ")"):
            self.next(); return params
        while True:
            self.skip_nl()
            params.append(self.expect("ID")[1])
            self.skip_nl()
            if self.at("OP", ","):
                self.next(); continue
            if self.at("OP", ")"):
                self.next(); break
            raise MpsError("参数表语法错误", self.peek()[2])
        return params

    def parse_function_body(self):
        self.expect("OP", "{")
        return self.parse_block_body(self.peek()[2])

# ==================== 管道(跨进程, 基于消息文件) ====================
class PipeManager:
    def __init__(self, owner):
        self.owner = owner
        if owner:
            self.dir = os.path.join(tempfile.gettempdir(),
                                    "mps_pipes_" + uuid.uuid4().hex[:8])
            os.makedirs(self.dir, exist_ok=True)
            atexit.register(self._cleanup)
        else:
            self.dir = os.environ["MPS_PIPE_DIR"]
            atexit.register(self._touch_exit)
        self.subs = {}          # name -> {"fn":..., "offset":字节}
        self.poller = None
        self.cbq = queue.Queue()

    def _cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _touch_exit(self):
        pass

    def _pdir(self, name):
        safe = re.sub(r"[^A-Za-z0-9_\-. ]", "_", str(name)) or "_"
        d = os.path.join(self.dir, safe)
        os.makedirs(d, exist_ok=True)
        return d

    def send(self, name, value):
        d = self._pdir(name)
        data = json.dumps({"id": uuid.uuid4().hex, "v": mps_to_json(value)},
                          ensure_ascii=False)
        with open(os.path.join(d, "msgs.jsonl"), "a", encoding="utf-8") as f:
            f.write(data + "\n")
        tmp = os.path.join(d, "last.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, os.path.join(d, "last.json"))

    def get(self, name):
        p = os.path.join(self._pdir(name), "last.json")
        if not os.path.exists(p): return UNDEF
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json_to_mps(json.load(f).get("v"))
        except Exception:
            return UNDEF

    def define(self, name, fn):
        d = self._pdir(name)
        p = os.path.join(d, "msgs.jsonl")
        off = os.path.getsize(p) if os.path.exists(p) else 0
        self.subs[str(name)] = {"fn": fn, "offset": off}
        self._start_poller()

    def _start_poller(self):
        if self.poller and self.poller.is_alive():
            return
        self.poller = threading.Thread(target=self._poll_loop, daemon=True)
        self.poller.start()

    def _poll_loop(self):
        while True:
            time.sleep(0.02)
            if not os.path.isdir(self.dir):
                self.cbq.put(None)   # 会话结束哨兵
                return
            for name, sub in list(self.subs.items()):
                p = os.path.join(self._pdir(name), "msgs.jsonl")
                if not os.path.exists(p): continue
                try:
                    with open(p, "rb") as f:
                        f.seek(sub["offset"])
                        raw = f.read()
                    if not raw: continue
                    # 只处理完整行, 未写完的尾巴留给下一轮
                    cut = raw.rfind(b"\n")
                    if cut < 0: continue
                    complete, raw = raw[:cut + 1], raw[cut + 1:]
                    sub["offset"] += len(complete)
                    for ln in complete.decode("utf-8", errors="replace").splitlines():
                        if not ln.strip(): continue
                        try:
                            msg = json.loads(ln)
                        except Exception:
                            continue
                        self.cbq.put((name, sub["fn"], json_to_mps(msg.get("v"))))
                except OSError:
                    pass

    def dispatch(self, interp):
        """在主线程里执行所有已到期的回调。"""
        while True:
            try:
                item = self.cbq.get_nowait()
            except queue.Empty:
                return
            if item is None:
                continue
            name, fn, val = item
            try:
                interp.call_value(fn, [val], 0)
            except ExitEx:
                interp.exit_flag = True
            except (BreakEx, ContinueEx, ReturnEx):
                pass
            except MpsError as e:
                sys.stderr.write("mps: 管道回调[%s]出错: %s%s\n" %
                                 (name, e.msg, " (line %s)" % e.line if e.line else ""))
            except Exception as e:
                sys.stderr.write("mps: 管道回调[%s]内部错误: %s\n" % (name, e))

# ==================== 环境 ====================
class Env:
    __slots__ = ("vars", "parent")
    def __init__(self, parent=None):
        self.vars = {}; self.parent = parent

    def get(self, name):
        e = self
        while e is not None:
            if name in e.vars: return e.vars[name]
            e = e.parent
        raise MpsError("未定义的变量: %s" % name)

    def has(self, name):
        e = self
        while e is not None:
            if name in e.vars: return True
            e = e.parent
        return False

    def set(self, name, val, global_env):
        e = self
        while e is not None:
            if name in e.vars:
                e.vars[name] = val; return
            e = e.parent
        global_env.vars[name] = val   # JS 风格: 未声明直接赋值落到全局

    def declare(self, name, val):
        self.vars[name] = val

# ==================== GUI (Tkinter) ====================
def _alive(w):
    try:
        return bool(w.winfo_exists())
    except Exception:
        return False

def _safe_call(ip, fn):
    try:
        ip.call_value(fn, [], 0)
    except ExitEx:
        ip.exit_flag = True
    except (BreakEx, ContinueEx, ReturnEx):
        pass
    except MpsError as e:
        sys.stderr.write("mps: 回调出错: %s%s\n" %
                         (e.msg, " (line %s)" % e.line if e.line else ""))

def gui_window(ip, args):
    import tkinter as tk
    title = to_display(args[0]) if args else "MPS"
    w = int(to_number(args[1])) if len(args) > 1 else 600
    h = int(to_number(args[2])) if len(args) > 2 else 400
    if ip.tk_root is None:
        root = tk.Tk(); ip.tk_root = root; ip.tk = tk
        root.geometry("%dx%d" % (w, h))
        widget = root
    else:
        widget = tk.Toplevel(ip.tk_root)
        widget.geometry("%dx%d" % (w, h))
    widget.title(title)
    return {
        "__tk__": widget, "__kind__": "window",
        "title": NativeFn(lambda a, ip2=ip: widget.title(to_display(a[0])) if _alive(widget) else UNDEF, "title"),
        "bg": NativeFn(lambda a, ip2=ip: widget.configure(bg=to_display(a[0])) if _alive(widget) else UNDEF, "bg"),
        "close": NativeFn(lambda a, ip2=ip: widget.destroy() if _alive(widget) else UNDEF, "close"),
    }

def gui_label(ip, args):
    win, text, x, y = args[0], (args[1] if len(args) > 1 else ""), \
                      (int(to_number(args[2])) if len(args) > 2 else 0), \
                      (int(to_number(args[3])) if len(args) > 3 else 0)
    tkw = win["__tk__"]
    lab = ip.tk.Label(tkw, text=to_display(text))
    lab.place(x=x, y=y)
    return {
        "__tk__": lab, "__kind__": "label",
        "set": NativeFn(lambda a: lab.config(text=to_display(a[0])) if _alive(lab) else UNDEF, "set"),
        "get": NativeFn(lambda a: lab.cget("text") if _alive(lab) else UNDEF, "get"),
        "destroy": NativeFn(lambda a: lab.destroy() if _alive(lab) else UNDEF, "destroy"),
    }

def gui_button(ip, args):
    win, text = args[0], to_display(args[1]) if len(args) > 1 else "button"
    x = int(to_number(args[2])) if len(args) > 2 else 0
    y = int(to_number(args[3])) if len(args) > 3 else 0
    fn = args[4] if len(args) > 4 else None
    tkw = win["__tk__"]
    btn = ip.tk.Button(tkw, text=text,
                       command=(lambda: _safe_call(ip, fn)) if fn is not None else None)
    btn.place(x=x, y=y)
    return {
        "__tk__": btn, "__kind__": "button",
        "set": NativeFn(lambda a: btn.config(text=to_display(a[0])) if _alive(btn) else UNDEF, "set"),
        "destroy": NativeFn(lambda a: btn.destroy() if _alive(btn) else UNDEF, "destroy"),
    }

def gui_input(ip, args):
    win = args[0]
    x = int(to_number(args[1])) if len(args) > 1 else 0
    y = int(to_number(args[2])) if len(args) > 2 else 0
    w = int(to_number(args[3])) if len(args) > 3 else 20
    tkw = win["__tk__"]
    sv = ip.tk.StringVar()
    ent = ip.tk.Entry(tkw, textvariable=sv, width=w)
    ent.place(x=x, y=y)
    return {
        "__tk__": ent, "__kind__": "input",
        "get": NativeFn(lambda a: sv.get(), "get"),
        "set": NativeFn(lambda a: sv.set(to_display(a[0])) if len(a) else sv.set(""), "set"),
        "destroy": NativeFn(lambda a: ent.destroy() if _alive(ent) else UNDEF, "destroy"),
    }

def gui_textarea(ip, args):
    win = args[0]
    x = int(to_number(args[1])) if len(args) > 1 else 0
    y = int(to_number(args[2])) if len(args) > 2 else 0
    w = int(to_number(args[3])) if len(args) > 3 else 30
    h = int(to_number(args[4])) if len(args) > 4 else 8
    tkw = win["__tk__"]
    txt = ip.tk.Text(tkw, width=w, height=h)
    txt.place(x=x, y=y)
    return {
        "__tk__": txt, "__kind__": "textarea",
        "get": NativeFn(lambda a: txt.get("1.0", "end-1c") if _alive(txt) else UNDEF, "get"),
        "set": NativeFn(lambda a: (txt.delete("1.0", "end"),
                                   txt.insert("1.0", to_display(a[0]))) if _alive(txt) else UNDEF, "set"),
        "append": NativeFn(lambda a: txt.insert("end", to_display(a[0])) if _alive(txt) else UNDEF, "append"),
        "clear": NativeFn(lambda a: txt.delete("1.0", "end") if _alive(txt) else UNDEF, "clear"),
        "destroy": NativeFn(lambda a: txt.destroy() if _alive(txt) else UNDEF, "destroy"),
    }

def gui_checkbox(ip, args):
    win = args[0]
    text = to_display(args[1]) if len(args) > 1 else ""
    x = int(to_number(args[2])) if len(args) > 2 else 0
    y = int(to_number(args[3])) if len(args) > 3 else 0
    tkw = win["__tk__"]
    bv = ip.tk.BooleanVar()
    cb = ip.tk.Checkbutton(tkw, text=text, variable=bv)
    cb.place(x=x, y=y)
    return {
        "__tk__": cb, "__kind__": "checkbox",
        "get": NativeFn(lambda a: bool(bv.get()), "get"),
        "set": NativeFn(lambda a: bv.set(truthy(a[0]) if a else False), "set"),
        "destroy": NativeFn(lambda a: cb.destroy() if _alive(cb) else UNDEF, "destroy"),
    }

def gui_alert(ip, args):
    from tkinter import messagebox
    messagebox.showinfo("MPS", to_display(args[0]) if args else "")
    return UNDEF

def gui_confirm(ip, args):
    from tkinter import messagebox
    return bool(messagebox.askyesno("MPS", to_display(args[0]) if args else ""))

def gui_prompt(ip, args):
    from tkinter import simpledialog
    r = simpledialog.askstring("MPS", to_display(args[0]) if args else "")
    return r if r is not None else None

# ==================== 解释器 ====================
class Interp:
    def __init__(self, owner):
        self.global_env = Env()
        self.pipes = PipeManager(owner)
        self.tk_root = None; self.tk = None
        self.tk_mainloop_ran = False
        self.exit_flag = False
        self.procs = {}
        self._pid = 0
        self.register_builtins()

    # ----- 函数调用 -----
    def call_value(self, fn, args, line=0):
        if isinstance(fn, NativeFn):
            return fn.call(args, self)
        if isinstance(fn, Closure):
            env = Env(fn.env)
            for i, p in enumerate(fn.params):
                env.declare(p, args[i] if i < len(args) else UNDEF)
            env.declare("arguments", list(args))
            try:
                self.exec_stmts(fn.body, env)
            except ReturnEx as r:
                return r.value
            return UNDEF
        raise MpsError("试图调用非函数值: %s" % to_display(fn), line)

    def maybe_dispatch(self):
        if self.pipes.subs and not self.pipes.cbq.empty():
            self.pipes.dispatch(self)

    # ----- 语句执行 -----
    def exec_stmts(self, stmts, env):
        for s in stmts:
            if s[0] == "funcdecl":
                env.declare(s[1], Closure(s[2], s[3], env, s[1]))
        for s in stmts:
            self.exec_stmt(s, env)

    def exec_stmt(self, s, env):
        tag = s[0]
        if tag == "exprstmt":
            self.eval_expr(s[1], env)
        elif tag == "vardecl":
            for name, e in s[1]:
                env.declare(name, self.eval_expr(e, env) if e is not None else UNDEF)
        elif tag == "funcdecl":
            env.declare(s[1], Closure(s[2], s[3], env, s[1]))
        elif tag == "block":
            self.exec_stmts(s[1], env)
        elif tag == "if":
            if truthy(self.eval_expr(s[1], env)):
                self.exec_stmt(s[2], env)
            elif s[3] is not None:
                self.exec_stmt(s[3], env)
        elif tag == "while":
            while truthy(self.eval_expr(s[1], env)):
                try:
                    self.exec_stmt(s[2], env)
                except BreakEx:
                    break
                except ContinueEx:
                    pass
                self.maybe_dispatch()
                if self.exit_flag: break
        elif tag == "for":
            if s[1] is not None: self.exec_stmt(s[1], env)
            while True:
                if s[2] is not None and not truthy(self.eval_expr(s[2], env)):
                    break
                try:
                    self.exec_stmt(s[4], env)   # body
                except BreakEx:
                    break
                except ContinueEx:
                    pass
                if s[3] is not None: self.eval_expr(s[3], env)   # step
                self.maybe_dispatch()
                if self.exit_flag: break
        elif tag == "forin":
            obj = self.eval_expr(s[2], env)
            if isinstance(obj, dict):
                items = [k for k in obj.keys() if not _dunder(k)]
            elif isinstance(obj, list):
                items = list(obj)
            elif isinstance(obj, str):
                items = list(obj)
            else:
                items = []
            for it in items:
                env.declare(s[1], it)
                try:
                    self.exec_stmt(s[3], env)
                except BreakEx:
                    break
                except ContinueEx:
                    pass
                self.maybe_dispatch()
        elif tag == "return":
            raise ReturnEx(self.eval_expr(s[1], env) if s[1] is not None else UNDEF)
        elif tag == "break":
            raise BreakEx()
        elif tag == "continue":
            raise ContinueEx()
        elif tag == "empty":
            pass
        else:
            raise MpsError("未知语句: %s" % tag)

    # ----- 表达式求值 -----
    def eval_expr(self, node, env):
        tag = node[0]
        if tag == "num" or tag == "str" or tag == "bool":
            return node[1]
        if tag == "null": return None
        if tag == "undef": return UNDEF
        if tag == "ident": return env.get(node[1])
        if tag == "array":
            return [self.eval_expr(x, env) for x in node[1]]
        if tag == "object":
            d = {}
            for k, ve in node[1]:
                d[k] = self.eval_expr(ve, env)
            return d
        if tag == "func":
            return Closure(node[1], node[2], env, node[3])
        if tag == "binop":
            op = node[1]
            if op == "&&":
                l = self.eval_expr(node[2], env)
                return self.eval_expr(node[3], env) if truthy(l) else l
            if op == "||":
                l = self.eval_expr(node[2], env)
                return l if truthy(l) else self.eval_expr(node[3], env)
            a = self.eval_expr(node[2], env)
            b = self.eval_expr(node[3], env)
            return binop(op, a, b, node[-1])
        if tag == "unary":
            op = node[1]
            v = self.eval_expr(node[2], env)
            if op == "!": return not truthy(v)
            if op == "-": return -to_number(v)
            if op == "+": return to_number(v)
            if op == "typeof": return type_name(v)
        if tag == "update":
            return self.eval_update(node, env)
        if tag == "assign":
            return self.eval_assign(node, env)
        if tag == "cond":
            return self.eval_expr(node[2], env) if truthy(self.eval_expr(node[1], env)) \
                else self.eval_expr(node[3], env)
        if tag == "call":
            fn = self.eval_expr(node[1], env)
            args = [self.eval_expr(a, env) for a in node[2]]
            return self.call_value(fn, args, node[-1])
        if tag == "member":
            obj = self.eval_expr(node[1], env)
            return self.member_get(obj, node[2], node[-1])
        if tag == "index":
            obj = self.eval_expr(node[1], env)
            idx = self.eval_expr(node[2], env)
            return self.index_get(obj, idx, node[-1])
        raise MpsError("未知表达式: %s" % tag, node[-1] if isinstance(node[-1], int) else None)

    def eval_target_get(self, target, env):
        if target[0] == "ident":
            return env.get(target[1])
        if target[0] == "member":
            return self.member_get(self.eval_expr(target[1], env), target[2], target[-1])
        if target[0] == "index":
            return self.index_get(self.eval_expr(target[1], env),
                                  self.eval_expr(target[2], env), target[-1])
        raise MpsError("非法赋值目标", target[-1])

    def assign_simple(self, target, val, env):
        if target[0] == "ident":
            env.set(target[1], val, self.global_env); return
        if target[0] == "member":
            obj = self.eval_expr(target[1], env)
            if isinstance(obj, dict):
                obj[target[2]] = val; return
            raise MpsError("不能给 %s 的属性赋值" % type_name(obj), target[-1])
        if target[0] == "index":
            obj = self.eval_expr(target[1], env)
            idx = self.eval_expr(target[2], env)
            if isinstance(obj, dict):
                obj[idx if isinstance(idx, str) else to_display(idx)] = val; return
            if isinstance(obj, list):
                i = int(to_number(idx))
                if i < 0: i += len(obj)
                while len(obj) <= i: obj.append(UNDEF)
                obj[i] = val; return
            raise MpsError("不能对 %s 做下标赋值" % type_name(obj), target[-1])
        raise MpsError("非法赋值目标", target[-1])

    def eval_assign(self, node, env):
        _, op, target, vexpr, line = node
        val = self.eval_expr(vexpr, env)
        if op != "=":
            cur = self.eval_target_get(target, env)
            val = binop(op[:-1], cur, val, line)
        self.assign_simple(target, val, env)
        return val

    def eval_update(self, node, env):
        _, op, target, prefix, line = node
        old = to_number(self.eval_target_get(target, env))
        new = old + (1 if op == "++" else -1)
        self.assign_simple(target, new, env)
        return new if prefix else old

    def member_get(self, obj, name, line=0):
        if isinstance(obj, dict):
            if name in obj: return obj[name]
            return UNDEF
        if isinstance(obj, list):
            if name == "length": return len(obj)
            def mk(f):
                return NativeFn(lambda a, ip=None: f(obj, a))
            if name == "push":
                return mk(lambda o, a: ([o.append(x) for x in a], len(o))[1])
            if name == "pop":
                return mk(lambda o, a: o.pop() if o else UNDEF)
            if name == "join":
                return mk(lambda o, a: (to_display(a[0]) if a else ",").join(to_display(x) for x in o))
            if name == "indexOf":
                return mk(lambda o, a: next((i for i, x in enumerate(o) if strict_eq(x, a[0] if a else UNDEF)), -1))
            if name == "includes":
                return mk(lambda o, a: any(strict_eq(x, a[0] if a else UNDEF) for x in o))
            if name == "slice":
                return mk(lambda o, a: o[int(to_number(a[0])) if len(a) > 0 else 0:
                                         int(to_number(a[1])) if len(a) > 1 else len(o)])
            if name == "reverse":
                return mk(lambda o, a: o.reverse() or o)
            return UNDEF
        if isinstance(obj, str):
            if name == "length": return len(obj)
            def mk(f):
                return NativeFn(lambda a, ip=None: f(obj, a))
            if name == "upper": return mk(lambda s, a: s.upper())
            if name == "lower": return mk(lambda s, a: s.lower())
            if name == "trim": return mk(lambda s, a: s.strip())
            if name == "split":
                return mk(lambda s, a: list(s) if (a and a[0] == "")
                          else (s.split(to_display(a[0])) if a else [s]))
            if name == "replace":
                return mk(lambda s, a: s.replace(to_display(a[0]), to_display(a[1])) if len(a) > 1 else s)
            if name == "indexOf":
                return mk(lambda s, a: s.find(to_display(a[0])) if a else -1)
            if name == "includes":
                return mk(lambda s, a: (to_display(a[0]) in s) if a else False)
            if name == "substring":
                return mk(lambda s, a: s[int(to_number(a[0])) if len(a) > 0 else 0:
                                         int(to_number(a[1])) if len(a) > 1 else len(s)])
            if name == "charAt":
                return mk(lambda s, a: s[int(to_number(a[0]))] if a and 0 <= int(to_number(a[0])) < len(s) else "")
            if name == "repeat":
                return mk(lambda s, a: s * int(to_number(a[0])) if a else "")
            return UNDEF
        raise MpsError("%s 没有属性 %s" % (type_name(obj), name), line)

    def index_get(self, obj, idx, line=0):
        if isinstance(obj, dict):
            key = idx if isinstance(idx, str) else to_display(idx)
            return obj.get(key, UNDEF)
        if isinstance(obj, list):
            i = idx if isinstance(idx, int) and not isinstance(idx, bool) else int(to_number(idx))
            if -len(obj) <= i < len(obj): return obj[i]
            return UNDEF
        if isinstance(obj, str):
            i = int(to_number(idx))
            if 0 <= i < len(obj): return obj[i]
            return UNDEF
        raise MpsError("%s 不支持下标访问" % type_name(obj), line)

    # ----- 内置库 -----
    def register_builtins(self):
        g = self.global_env
        ip = self

        def nat(name, fn):
            g.declare(name, NativeFn(fn, name))

        def mps_print(args, _):
            sys.stdout.write(" ".join(to_display(a) for a in args) + "\n")
            return UNDEF

        nat("print", mps_print)
        g.declare("console", {"log": NativeFn(mps_print, "log"),
                              "error": NativeFn(lambda a, _: (sys.stderr.write(" ".join(to_display(x) for x in a) + "\n"), UNDEF)[1], "error"),
                              "warn": NativeFn(mps_print, "warn")})

        nat("len", lambda a, _: len(a[0]) if a and isinstance(a[0], (str, list, dict)) else 0)
        nat("str", lambda a, _: to_display(a[0]) if a else "")
        nat("num", lambda a, _: to_number(a[0]) if a else float("nan"))
        nat("int", lambda a, _: int(to_number(a[0])) if a and not math.isnan(to_number(a[0])) else 0)
        nat("float", lambda a, _: float(to_number(a[0])) if a else float("nan"))
        nat("bool", lambda a, _: truthy(a[0]) if a else False)
        nat("type", lambda a, _: type_name(a[0]) if a else "undefined")
        nat("keys", lambda a, _: [k for k in a[0].keys() if not _dunder(k)] if a and isinstance(a[0], dict) else [])
        nat("values", lambda a, _: [v for k, v in a[0].items() if not _dunder(k)] if a and isinstance(a[0], dict) else [])
        nat("to_json", lambda a, _: compact_json(a[0]) if a else "")
        nat("from_json", lambda a, _: json_to_mps(json.loads(to_display(a[0]))) if a else UNDEF)
        nat("rand", lambda a, _: random.randint(0, int(to_number(a[0])) - 1) if a and to_number(a[0]) > 0 else 0)
        nat("randf", lambda a, _: random.random())
        nat("floor", lambda a, _: math.floor(to_number(a[0])) if a else 0)
        nat("ceil", lambda a, _: math.ceil(to_number(a[0])) if a else 0)
        nat("round", lambda a, _: round(to_number(a[0])) if a else 0)
        nat("abs", lambda a, _: abs(to_number(a[0])) if a else 0)
        nat("sqrt", lambda a, _: math.sqrt(to_number(a[0])) if a else float("nan"))
        nat("pow", lambda a, _: to_number(a[0]) ** to_number(a[1]) if len(a) > 1 else float("nan"))
        nat("min", lambda a, _: min(to_number(x) for x in a) if a else float("nan"))
        nat("max", lambda a, _: max(to_number(x) for x in a) if a else float("nan"))
        nat("time", lambda a, _: time.time())
        nat("date", lambda a, _: time.strftime(to_display(a[0]) if a else "%Y-%m-%d %H:%M:%S"))

        def mps_sleep(args, _):
            sec = to_number(args[0]) if args else 0
            end = time.time() + max(0.0, sec)
            while time.time() < end and not ip.exit_flag:
                ip.pipes.dispatch(ip)
                time.sleep(0.01)
            return UNDEF
        nat("sleep", mps_sleep)

        def mps_exit(args, _):
            ip.exit_flag = True
            raise ExitEx()
        nat("exit", mps_exit)

        # ----- 多进程 -----
        def mps_newp(args, _):
            if len(args) < 1:
                raise MpsError("newp() 需要 source code 参数")
            code = to_display(args[0])
            pname = to_display(args[1]) if len(args) > 1 else "main"
            ip.pipes._pdir(pname)          # 创建/使用管道
            ip._pid += 1
            pid = ip._pid
            cfile = os.path.join(ip.pipes.dir, "proc%d.mps" % pid)
            with open(cfile, "w", encoding="utf-8") as f:
                f.write(code)
            env = os.environ.copy()
            env["MPS_PIPE_DIR"] = ip.pipes.dir
            interp_path = os.path.abspath(__file__)
            logf = open(os.path.join(ip.pipes.dir, "proc%d.log" % pid), "wb")
            kwargs = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            popen = subprocess.Popen([sys.executable, interp_path, cfile],
                                     env=env, stdout=logf,
                                     stderr=subprocess.STDOUT, **kwargs)
            ip.procs[pid] = popen
            return pid

        def mps_kill(args, _):
            pid = int(to_number(args[0]))
            p = ip.procs.get(pid)
            if p:
                p.terminate(); return True
            return False

        nat("newp", mps_newp)
        nat("kill", mps_kill)
        nat("procs", lambda a, _: list(ip.procs.keys()))

        # ----- 管道 -----
        g.declare("pipe", {
            "send": NativeFn(lambda a, _: (ip.pipes.send(to_display(a[0]), a[1] if len(a) > 1 else UNDEF), UNDEF)[1]
                             if len(a) > 0 else UNDEF, "send"),
            "def": NativeFn(lambda a, _: (ip.pipes.define(to_display(a[0]), a[1]), UNDEF)[1]
                            if len(a) > 1 else UNDEF, "def"),
            "get": NativeFn(lambda a, _: ip.pipes.get(to_display(a[0])) if a else UNDEF, "get"),
        })

        # ----- GUI -----
        g.declare("gui", {
            "window": NativeFn(lambda a, _: gui_window(ip, a), "window"),
            "label": NativeFn(lambda a, _: gui_label(ip, a) if a else UNDEF, "label"),
            "button": NativeFn(lambda a, _: gui_button(ip, a) if a else UNDEF, "button"),
            "input": NativeFn(lambda a, _: gui_input(ip, a) if a else UNDEF, "input"),
            "textarea": NativeFn(lambda a, _: gui_textarea(ip, a) if a else UNDEF, "textarea"),
            "checkbox": NativeFn(lambda a, _: gui_checkbox(ip, a) if a else UNDEF, "checkbox"),
            "alert": NativeFn(lambda a, _: gui_alert(ip, a), "alert"),
            "confirm": NativeFn(lambda a, _: gui_confirm(ip, a), "confirm"),
            "prompt": NativeFn(lambda a, _: gui_prompt(ip, a), "prompt"),
            "run": NativeFn(lambda a, _: ip.gui_mainloop(), "run"),
            "update": NativeFn(lambda a, _: (ip.tk_root.update() if ip.tk_root else None,
                                             ip.pipes.dispatch(ip), UNDEF)[2], "update"),
        })

    # ----- GUI 主循环 -----
    def gui_mainloop(self):
        if self.tk_root is None:
            raise MpsError("gui.run(): 没有可运行的窗口")
        self.tk_mainloop_ran = True
        root = self.tk_root

        def tick():
            try:
                self.pipes.dispatch(self)
                if self.exit_flag or not os.path.isdir(self.pipes.dir):
                    root.quit()
                    return
                root.after(30, tick)
            except Exception:
                root.quit()

        root.after(30, tick)
        try:
            root.mainloop()
        except Exception:
            pass

    # ----- 运行入口 -----
    def run(self, stmts):
        try:
            self.exec_stmts(stmts, self.global_env)
        except ExitEx:
            pass
        # 收尾: 派发剩余回调
        self.pipes.dispatch(self)
        if self.tk_root is not None and not self.tk_mainloop_ran:
            # 窗口还开着 -> 自动进 GUI 事件循环
            self.gui_mainloop()
        elif self.pipes.subs and not self.exit_flag:
            # 有管道订阅且没用 GUI -> 常驻等消息, 直到 exit() 或会话目录被清
            while not self.exit_flag and os.path.isdir(self.pipes.dir):
                self.pipes.dispatch(self)
                time.sleep(0.05)

# ==================== 主入口 ====================
def main():
    if len(sys.argv) < 2:
        sys.stderr.write("用法: python mps.py <script.mps>\n")
        sys.exit(2)
    path = sys.argv[1]
    try:
        with open(path, "r", encoding="utf-8") as f:
            src = f.read()
    except OSError as e:
        sys.stderr.write("mps: 无法读取文件 %s: %s\n" % (path, e))
        sys.exit(2)
    owner = "MPS_PIPE_DIR" not in os.environ
    interp = Interp(owner)
    try:
        toks = tokenize(src)
        ast = Parser(toks).parse_program()
        interp.run(ast)
    except MpsError as e:
        sys.stderr.write("mps: %s%s\n" % (e.msg, " (line %s)" % e.line if e.line else ""))
        sys.exit(1)
    except RecursionError:
        sys.stderr.write("mps: 递归太深\n")
        sys.exit(1)

if __name__ == "__main__":
    main()
