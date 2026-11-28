import math
import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

TRANSFORMACIONES = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)


def normalizar_expresion(expr_str: str) -> str:
    s = (expr_str or "").strip()
    if "=" in s:
        s = s.split("=", 1)[1].strip()

    reemplazos = [
        ("/", "*"),
        ("÷", "/"),
        ("²", "**2"),
        ("³", "**3"),
        ("π", "pi"),
        ("arcsen(", "asin("),
        ("arccos(", "acos("),
        ("arctan(", "atan("),
        ("sen(", "sin("),
        ("ln(", "log("),
        ("√(", "sqrt("),
        ("e^(", "exp("),
        (",", "."),
    ]
    for viejo, nuevo in reemplazos:
        s = s.replace(viejo, nuevo)
    return s


def parsear_funcion(expr_str: str):
    x = sp.Symbol("x", real=True)
    limpio = normalizar_expresion(expr_str)
    if not limpio:
        raise ValueError("Escribe una función primero.")

    locales = {
        "x": x,
        "sin": sp.sin,
        "cos": sp.cos,
        "tan": sp.tan,
        "asin": sp.asin,
        "acos": sp.acos,
        "atan": sp.atan,
        "log": sp.log,
        "log10": lambda u: sp.log(u, 10),
        "sqrt": sp.sqrt,
        "exp": sp.exp,
        "abs": sp.Abs,
        "pi": sp.pi,
        "e": sp.E,
    }
    expr = parse_expr(limpio, local_dict=locales, transformations=TRANSFORMACIONES)
    return x, expr


def _fn_segura(fn_num, xv: float):
    try:
        yv = fn_num(xv)
        if isinstance(yv, complex):
            return None
        yv = float(yv)
        if not math.isfinite(yv):
            return None
        return yv
    except Exception:
        return None


def generar_puntos_seguros(fn_num, x_min: float, x_max: float, n: int = 1420):
    puntos = []
    paso = (x_max - x_min) / n
    y_anterior = None
    max_y = max(abs(x_min), abs(x_max)) * 12

    for i in range(n + 1):
        xv = x_min + i * paso
        yv = _fn_segura(fn_num, xv)
        if yv is None or abs(yv) > max_y:
            puntos.append(None)
            y_anterior = None
            continue

        if y_anterior is not None and abs(yv - y_anterior) > max_y * 0.45:
            puntos.append(None)

        puntos.append((xv, yv))
        y_anterior = yv

    return puntos


def _detectar_simetria(f, x) -> str:
    try:
        f_neg = f.subs(x, -x)
        if sp.simplify(f_neg - f) == 0:
            return "Par (simétrica respecto al eje Y)"
        if sp.simplify(f_neg + f) == 0:
            return "Impar (simétrica respecto al origen)"
    except Exception:
        pass
    return "Ninguna"


def _buscar_ceros(expr, x, fn_num, x_min: float, x_max: float):
    valores = []

    def agregar(val_float: float):
        if not math.isfinite(val_float) or abs(val_float) > 1e6:
            return
        r = round(val_float, 2)
        if all(abs(r - existente) > 0.03 for existente in valores):
            valores.append(r)

    # 1. Intento simbólico
    try:
        sols = sp.solve(sp.Eq(expr, 0), x)
        for s in sols:
            if s.is_real and s.is_finite:
                agregar(float(s))
    except Exception:
        pass

    # 2. Apoyo numérico por cambio de signo en el intervalo visible
    n_grid = 200
    paso = (x_max - x_min) / n_grid
    prev_x = x_min
    prev_y = _fn_segura(fn_num, prev_x)

    for i in range(1, n_grid + 1):
        curr_x = x_min + i * paso
        curr_y = _fn_segura(fn_num, curr_x)
        if prev_y is not None and curr_y is not None:
            if abs(curr_y) < 1e-9:
                agregar(curr_x)
            elif prev_y * curr_y < 0 and abs(curr_y - prev_y) < 50:
                try:
                    raiz = sp.nsolve(expr, x, (prev_x + curr_x) / 2.0)
                    if raiz.is_real and raiz.is_finite:
                        agregar(float(raiz))
                except Exception:
                    agregar((prev_x + curr_x) / 2.0)
        prev_x, prev_y = curr_x, curr_y

    return sorted(valores)


def _tramos_signo(fn_deriv, fn_eval, x_min: float, x_max: float, n: int = 240):
    paso = (x_max - x_min) / n
    pos_tramos = []
    neg_tramos = []

    for i in range(n):
        a = x_min + i * paso
        b = a + paso
        mid = (a + b) / 2.0
        # Verifica que tanto el punto medio como los extremos sean evaluables
        if (
            _fn_segura(fn_eval, a) is None
            or _fn_segura(fn_eval, mid) is None
            or _fn_segura(fn_eval, b) is None
        ):
            continue
        d_val = _fn_segura(fn_deriv, mid)
        if d_val is None:
            continue
        if d_val > 1e-5:
            pos_tramos.append((a, b))
        elif d_val < -1e-5:
            neg_tramos.append((a, b))

    def unir(tramos):
        if not tramos:
            return "—"
        unidos = [list(tramos[0])]
        for a, b in tramos[1:]:
            if abs(a - unidos[-1][1]) <= paso * 1.2:
                unidos[-1][1] = b
            else:
                unidos.append([a, b])
        return ", ".join(f"({round(u[0], 1)}, {round(u[1], 1)})" for u in unidos[:3])

    return unir(pos_tramos), unir(neg_tramos)


def _detectar_asintotas(f, x, x_min: float, x_max: float):
    asintotas = []

    # Horizontales
    for dir_inf, tag in [(sp.oo, "+∞"), (-sp.oo, "-∞")]:
        try:
            lim_val = sp.limit(f, x, dir_inf)
            if lim_val.is_real and lim_val.is_finite:
                txt = f"y = {round(float(lim_val), 2)} (x → {tag})"
                if txt not in asintotas:
                    asintotas.append(txt)
        except Exception:
            pass

    # Verticales candidatas desde el denominador
    candidatos_x = []
    try:
        _, den = sp.fraction(sp.together(f))
        if den != 1:
            sols_den = sp.solveset(sp.Eq(den, 0), x, domain=sp.S.Reals)
            if isinstance(sols_den, sp.FiniteSet):
                for val in sols_den:
                    if val.is_real and val.is_finite:
                        candidatos_x.append(val)
    except Exception:
        pass

    for c_sym in candidatos_x[:6]:
        try:
            lim_izq = sp.limit(f, x, c_sym, dir="-")
            lim_der = sp.limit(f, x, c_sym, dir="+")
            es_inf_izq = lim_izq in (sp.oo, -sp.oo) or (
                lim_izq.is_infinite and lim_izq.is_extended_real
            )
            es_inf_der = lim_der in (sp.oo, -sp.oo) or (
                lim_der.is_infinite and lim_der.is_extended_real
            )
            if es_inf_izq or es_inf_der:
                xc = round(float(c_sym), 2)
                if x_min - 1 <= float(c_sym) <= x_max + 1:
                    txt = f"x = {xc} (vertical)"
                    if txt not in asintotas:
                        asintotas.append(txt)
        except Exception:
            pass

    return "\n".join(asintotas) if asintotas else "No detectadas"


def analizar_curva(expr_str: str, x_min: float = -6.0, x_max: float = 6.0):
    x, f = parsear_funcion(expr_str)
    fn_f = sp.lambdify(x, f, modules=["math"])
    puntos = generar_puntos_seguros(fn_f, x_min, x_max)

    # 1. Dominio
    try:
        dom = sp.calculus.util.continuous_domain(f, x, sp.S.Reals)
        dominio_txt = str(dom).replace("oo", "+∞").replace("-+∞", "-∞")
    except Exception:
        dominio_txt = "Revisar en el gráfico"

    # 2. Simetría
    simetria_txt = _detectar_simetria(f, x)

    # 3. Interceptos
    cortes = []
    y0 = _fn_segura(fn_f, 0.0)
    if y0 is not None and abs(y0) < 1e6:
        cortes.append(f"Y: (0, {round(y0, 2)})")

    raices_x = _buscar_ceros(f, x, fn_f, x_min, x_max)
    if raices_x:
        cortes.insert(0, "X: ≈ " + ", ".join(str(v) for v in raices_x[:5]))
    interceptos_txt = "\n".join(cortes) if cortes else "No determinados"

    # 4. Derivadas, críticos, monotonía, concavidad e inflexión
    f1 = sp.diff(f, x)
    f2 = sp.diff(f1, x)
    fn_f1 = sp.lambdify(x, f1, modules=["math"])
    fn_f2 = sp.lambdify(x, f2, modules=["math"])

    xs_criticos = _buscar_ceros(f1, x, fn_f1, x_min, x_max)
    criticos_txt = []
    for xc in xs_criticos[:5]:
        yc = _fn_segura(fn_f, xc)
        if yc is not None and abs(yc) < 1e6:
            c2_val = _fn_segura(fn_f2, xc)
            tag = "Crítico"
            if c2_val is not None:
                if c2_val < -1e-5:
                    tag = "Máx"
                elif c2_val > 1e-5:
                    tag = "Mín"
            criticos_txt.append(f"{tag} ({xc}, {round(yc, 2)})")

    xs_inflexion = _buscar_ceros(f2, x, fn_f2, x_min, x_max)
    inflexion_txt = []
    for xi in xs_inflexion[:5]:
        yi = _fn_segura(fn_f, xi)
        if yi is not None and abs(yi) < 1e6:
            inflexion_txt.append(f"({xi}, {round(yi, 2)})")

    crece_txt, decrece_txt = _tramos_signo(fn_f1, fn_f, x_min, x_max)
    arriba_txt, abajo_txt = _tramos_signo(fn_f2, fn_f, x_min, x_max)

    # 5. Asíntotas
    asintotas_txt = _detectar_asintotas(f, x, x_min, x_max)

    return {
        "puntos": puntos,
        "dominio": dominio_txt,
        "simetria": simetria_txt,
        "interceptos": interceptos_txt,
        "monotonia": f"Creciente: {crece_txt}\nDecreciente: {decrece_txt}",
        "concavidad": f"Cóncava arriba: {arriba_txt}\nCóncava abajo: {abajo_txt}",
        "criticos": " ; ".join(criticos_txt) if criticos_txt else "No determinados",
        "inflexion": ", ".join(inflexion_txt) if inflexion_txt else "No determinados",
        "asintotas": asintotas_txt,
    }