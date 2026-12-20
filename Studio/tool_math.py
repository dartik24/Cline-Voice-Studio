"""Bounded numeric tools and a one-variable polynomial evaluator. No eval or shell."""
import ast
import math
import operator
from statistics import mean, median, pstdev

import numpy as np
from numpy.polynomial import Polynomial


def expression(source, symbolic=False):
    tree = ast.parse(source.replace("^","**"),mode="eval")
    if len(list(ast.walk(tree)))>100:
        raise ValueError("Use a shorter expression.")
    functions = {key:getattr(math,key) for key in ("sqrt","sin","cos","tan","log","log10","exp","floor","ceil")}
    functions["abs"] = abs
    ops = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
           ast.Pow:operator.pow,ast.Mod:operator.mod}

    def visit(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            result = node.value
        elif isinstance(node,ast.Name) and node.id in ("pi","e"):
            result = getattr(math,node.id)
        elif symbolic and isinstance(node,ast.Name) and node.id=="x":
            result = Polynomial([0,1])
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            result = visit(node.operand)*(-1 if isinstance(node.op,ast.USub) else 1)
        elif isinstance(node,ast.BinOp) and type(node.op) in ops:
            a,b = visit(node.left),visit(node.right)
            if isinstance(node.op,ast.Pow) and (type(b) is not int or abs(b)>32):
                raise ValueError("Powers must be integers between -32 and 32.")
            if isinstance(b,Polynomial) and isinstance(node.op,(ast.Div,ast.Mod)):
                raise ValueError("Divide by a number only.")
            result = ops[type(node.op)](a,b)
        elif (isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in functions
              and len(node.args)==1 and not node.keywords):
            result = functions[node.func.id](visit(node.args[0]))
        else:
            raise ValueError("Unsupported arithmetic expression.")
        if isinstance(result,Polynomial):
            if result.degree()>32 or not np.isfinite(result.coef).all():
                raise ValueError("Polynomial too large.")
        elif not math.isfinite(result) or abs(result)>1e100:
            raise ValueError("Number too large.")
        return result
    return visit(tree.body)


def symbolic(args):
    poly = expression(args["expression"],True)
    if not isinstance(poly,Polynomial):
        poly = Polynomial([poly])
    op = args["operation"]
    if op=="solve":
        if not 1<=poly.degree()<=2:
            raise ValueError("Supply a linear or quadratic polynomial equal to zero.")
        return {"roots":[str(x) for x in poly.roots()]}
    if op=="differentiate":
        poly = poly.deriv()
    if op=="integrate":
        poly = poly.integ()
    terms = []
    for power,c in reversed(list(enumerate(poly.coef))):
        if c:
            suffix = "" if not power else "*x" if power==1 else "*x^"+str(power)
            terms.append(f"{c:+.12g}"+suffix)
    return {"result":("".join(terms).lstrip("+") or "0")+(" + C" if op=="integrate" else "")}


UNITS = [
    {"mm":.001,"cm":.01,"m":1,"km":1000,"in":.0254,"ft":.3048,"mi":1609.344},
    {"ms":.001,"s":1,"min":60,"h":3600,"day":86400},
    {"mg":.001,"g":1,"kg":1000,"lb":453.59237,"oz":28.349523125},
    {"m/s":1,"km/h":1/3.6,"mph":.44704},
    {"b":1,"kb":1000,"mb":1e6,"gb":1e9,"kib":1024,"mib":2**20,"gib":2**30}
]


def convert(value,source,target):
    source,target = source.lower(),target.lower()
    if source in ("c","f","k") and target in ("c","f","k"):
        c = {"c":value,"f":(value-32)*5/9,"k":value-273.15}[source]
        return {"c":c,"f":c*9/5+32,"k":c+273.15}[target]
    for group in UNITS:
        if source in group and target in group:
            return value*group[source]/group[target]
    raise ValueError("Unsupported or incompatible units.")


def compute(name,args):
    if name=="calculator":
        return {"result":expression(args["expression"])}
    if name=="symbolic_math":
        return symbolic(args)
    if name=="unit_converter":
        return {"result":convert(args["value"],args["from_unit"],args["to_unit"])}
    values = args["values"]
    if name=="curve_fitting":
        degree = args.get("degree",1)
        if len(set(args["x"]))<=degree:
            raise ValueError("Provide more distinct x values than the degree.")
        return {"coefficients":np.polyfit(args["x"],values,degree).tolist(),"order":"highest power first"}
    if name=="monte_carlo":
        rng = np.random.default_rng(42)
        trials = args.get("trials",1000)
        samples = [rng.choice(values,size=(min(100,trials-i),len(values))).mean(axis=1) for i in range(0,trials,100)]
        return {"mean":mean(values),"interval":np.percentile(np.concatenate(samples),[2.5,97.5]).tolist(),"trials":trials}
    result = {"count":len(values),"mean":mean(values),"median":median(values),"std":pstdev(values),
              "quartiles":np.percentile(values,[25,75]).tolist(),"min":min(values),"max":max(values)}
    if name=="balance_analysis":
        result["win_rate"] = sum(v>=args["value"] for v in values)/len(values)
    if name in ("measure_fps","frame_analysis"):
        if min(values)<=0:
            raise ValueError("Frame durations must be positive.")
        result.update(fps=1000/mean(values),p99_ms=float(np.percentile(values,99)),
                      slow_frames=[i for i,v in enumerate(values) if v>1.5*median(values)][:50])
    return result
