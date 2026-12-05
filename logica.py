import math
import re
import threading
import time

import sympy as sp
from sympy.calculus.util import continuous_domain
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

# Tiempo máximo total (segundos) que pueden consumir los cálculos simbólicos
# de un análisis. Los cálculos numéricos no cuentan: son rápidos.
LIMITE_TOTAL_SEG = 10.0

# Máximo de puntos/intervalos que se listan en cada propiedad (las funciones
# periódicas, como sen(x), tienen muchos); si hay más se añade "…".
MAX_MOSTRAR = 8


# ---------------------------------------------------------------------------
# Utilidades generales
# ---------------------------------------------------------------------------

def _con_limite(func, segundos: float, defecto=None):
    """Ejecuta func() en un hilo y devuelve `defecto` si tarda más de `segundos`.

    Python no permite matar un hilo: si se agota el tiempo, el cálculo sigue en
    segundo plano hasta terminar, pero su resultado se descarta y la app no se
    queda esperando.
    """
    resultado = [defecto]

    def objetivo():
        try:
            resultado[0] = func()
        except Exception:
            resultado[0] = defecto

    hilo = threading.Thread(target=objetivo, daemon=True)
    hilo.start()
    hilo.join(segundos)
    if hilo.is_alive():
        return defecto
    return resultado[0]


class _Presupuesto:
    """Reparte un tiempo total entre varios cálculos simbólicos."""

    def __init__(self, total: float):
        self.fin = time.monotonic() + total

    def restante(self) -> float:
        return max(0.0, self.fin - time.monotonic())

    def ejecutar(self, func, maximo: float, defecto=None):
        t = min(maximo, self.restante())
        if t <= 0.05:
            return defecto
        return _con_limite(func, t, defecto)


def _r(v, dec: int = 2) -> str:
    """Redondea para mostrar: 1.0 -> '1', -0.0 -> '0', 1.1547 -> '1.15'."""
    v = float(v)
    r = round(v, dec)
    if r == 0:
        if v != 0 and abs(v) >= 1e-9:
            return f"{v:.2g}"  # valor pequeño pero distinto de cero (p. ej. 0.004)
        r = 0.0
    txt = f"{r:.{dec}f}".rstrip("0").rstrip(".")
    return txt or "0"


def _unicos(valores, tol: float = 1e-6):
    salida = []
    for v in sorted(valores):
        if not salida or abs(v - salida[-1]) > tol:
            salida.append(v)
    return salida


def _percentil(ordenados, q: float):
    return ordenados[int(q * (len(ordenados) - 1))]


# ---------------------------------------------------------------------------
# Entrada
# ---------------------------------------------------------------------------

def normalizar_expresion(expr_str: str) -> str:
    s = (expr_str or "").strip()
    if "=" in s:
        s = s.split("=", 1)[1].strip()

    reemplazos = [
        ("×", "*"),
        ("÷", "/"),
        ("²", "**2"),
        ("³", "**3"),
        ("π", "pi"),
        ("arcsen(", "asin("),
        ("arccos(", "acos("),
        ("arctan(", "atan("),
        ("arcsin(", "asin("),
        ("arctg(", "atan("),
        ("ctg(", "cot("),
        ("cosec(", "csc("),
        ("sen(", "sin("),
        ("tg(", "tan("),
        ("ln(", "log("),
        ("√(", "sqrt("),
        ("e^(", "exp("),
    ]
    for viejo, nuevo in reemplazos:
        s = s.replace(viejo, nuevo)

    # Coma decimal solo entre dígitos ("2,5" -> "2.5"); así "log(x, 2)" sigue
    # funcionando como función de dos argumentos.
    s = re.sub(r"(?<=\d),(?=\d)", ".", s)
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
    if not isinstance(expr, sp.Expr):
        raise ValueError("La expresión no es una función de x.")
    # sympy convierte x/0, 1/0, 1/(x-x), log(0)... en zoo (infinito complejo) o nan
    if expr.has(sp.zoo, sp.nan, sp.oo, -sp.oo):
        raise ValueError(
            "hay una división entre cero (o un valor infinito) que no se puede "
            "evitar, así que la función no está definida."
        )
    otras = sorted(str(s) for s in expr.free_symbols if s != x)
    if otras:
        raise ValueError(f"Variable desconocida: {', '.join(otras)}. Usa solo x.")
    return x, expr


# ---------------------------------------------------------------------------
# Evaluación numérica
# ---------------------------------------------------------------------------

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


def _biseccion_signo(fn, a: float, b: float, ya: float) -> float:
    for _ in range(80):
        m = (a + b) / 2.0
        ym = _fn_segura(fn, m)
        if ym is None or ym == 0.0:
            return m
        if (ym > 0) == (ya > 0):
            a, ya = m, ym
        else:
            b = m
    return (a + b) / 2.0


def _biseccion_dominio(fn, a: float, b: float, a_definido: bool) -> float:
    for _ in range(80):
        m = (a + b) / 2.0
        if (_fn_segura(fn, m) is not None) == a_definido:
            a = m
        else:
            b = m
    return (a + b) / 2.0


def _minimo_abs(fn, a: float, b: float) -> float:
    def g(t):
        y = _fn_segura(fn, t)
        return abs(y) if y is not None else math.inf

    for _ in range(100):
        m1 = a + (b - a) / 3.0
        m2 = b - (b - a) / 3.0
        if g(m1) < g(m2):
            b = m2
        else:
            a = m1
    return (a + b) / 2.0


def _explorar(fn, x_min: float, x_max: float, n: int = 800):
    """Recorre el intervalo y devuelve (ceros, polos, bordes_de_dominio)."""
    paso = (x_max - x_min) / n
    xs = [x_min + i * paso for i in range(n + 1)]
    ys = [_fn_segura(fn, xv) for xv in xs]
    ceros, polos, bordes = [], [], []

    for i in range(n):
        a, b, ya, yb = xs[i], xs[i + 1], ys[i], ys[i + 1]
        if (ya is None) != (yb is None):
            bordes.append(_biseccion_dominio(fn, a, b, ya is not None))
        elif ya is not None and yb is not None:
            if ya == 0.0:
                ceros.append(a)
            elif ya * yb < 0:
                c = _biseccion_signo(fn, a, b, ya)
                yc = _fn_segura(fn, c)
                # En una raíz |f| baja; en un polo |f| se dispara.
                if yc is not None and abs(yc) <= min(abs(ya), abs(yb)):
                    ceros.append(c)
                else:
                    polos.append(c)
    if ys[n] == 0.0:
        ceros.append(xs[n])

    # Raíces que tocan el eje sin cruzarlo (por ejemplo x² en 0).
    revisados = 0
    for i in range(1, n):
        y0, y1, y2 = ys[i - 1], ys[i], ys[i + 1]
        if y0 is None or y1 is None or y2 is None:
            continue
        if not (y0 * y1 > 0 and y1 * y2 > 0):
            continue
        if abs(y1) <= abs(y0) and abs(y1) <= abs(y2):
            c = _minimo_abs(fn, xs[i - 1], xs[i + 1])
            yc = _fn_segura(fn, c)
            if yc is not None and abs(yc) < 1e-9:
                ceros.append(c)
            revisados += 1
            if revisados > 60:
                break

    return ceros, polos, bordes


def _buscar_ceros(expr, x, fn_num, x_min: float, x_max: float, pres: _Presupuesto):
    """Ceros de expr en [x_min, x_max] (sin redondear) + polos y bordes."""
    ceros, polos, bordes = _explorar(fn_num, x_min, x_max)

    def simbolico():
        salida = []
        for s in sp.solve(sp.Eq(expr, 0), x):
            v = complex(sp.N(s))
            if abs(v.imag) < 1e-9:
                salida.append(v.real)
        return salida

    for v in pres.ejecutar(simbolico, 2.0, []) or []:
        if math.isfinite(v) and x_min <= v <= x_max:
            ceros.append(v)

    return _unicos(ceros), _unicos(polos), _unicos(bordes)


def generar_puntos_seguros(fn_num, x_min: float, x_max: float, cortes=(), n: int = 600):
    """Puntos de la curva; None marca un corte en el trazo."""
    paso = (x_max - x_min) / n
    xs = [x_min + i * paso for i in range(n + 1)]
    ys = [_fn_segura(fn_num, xv) for xv in xs]

    validos = sorted(y for y in ys if y is not None)
    if not validos:
        return [None] * (n + 1)

    # Límite vertical robusto: se basa en los valores típicos de la curva
    # (percentiles 5 y 95), no en el ancho del eje X.
    p5, p95 = _percentil(validos, 0.05), _percentil(validos, 0.95)
    rango = p95 - p5
    if rango < 1e-9:
        rango = max(1.0, abs(p95))
    lim_bajo, lim_alto = p5 - 4 * rango, p95 + 4 * rango
    cortes = sorted(cortes)

    puntos = []
    anterior = None
    for xv, yv in zip(xs, ys):
        if yv is None or not (lim_bajo <= yv <= lim_alto):
            puntos.append(None)
            anterior = None
            continue
        if anterior is not None:
            xa, ya = anterior
            cruza_corte = any(xa < c < xv for c in cortes)
            if cruza_corte or abs(yv - ya) > 3 * rango:
                puntos.append(None)
        puntos.append((xv, yv))
        anterior = (xv, yv)

    return puntos


# ---------------------------------------------------------------------------
# Propiedades
# ---------------------------------------------------------------------------

def _fmt_expr(v) -> str:
    return (
        str(v)
        .replace("**", "^")
        .replace("sqrt", "√")
        .replace("pi", "π")
        .replace("*", "")
    )


def _fmt_num(v) -> str:
    if v == sp.oo:
        return "+∞"
    if v == -sp.oo:
        return "-∞"
    if v.is_Rational:
        return str(v)
    txt = _fmt_expr(v)
    if len(txt) > 12:
        return _r(float(v), 3)
    return txt


def _lineal_imageset(p):
    """ImageSet {a + b·n : n ∈ ℤ} -> (a, b), o None si no tiene esa forma."""
    if not isinstance(p, sp.ImageSet) or p.base_set != sp.S.Integers:
        return None
    lam = p.lamda
    if len(lam.variables) != 1:
        return None
    v = lam.variables[0]
    e = sp.expand(lam.expr)
    b = e.coeff(v, 1)
    a = sp.simplify(e - b * v)
    if b == 0 or a.has(v):
        return None
    return a, b


def _fusionar_lineales(partes):
    """Une familias {a_i + b·n} del mismo periodo b si los a_i están equiespaciados.

    Ejemplo (tan x): {π/2 + 2πn} ∪ {3π/2 + 2πn}  ->  {π/2 + πn}.
    """
    b = partes[0][1]
    try:
        if any(sp.simplify(p[1] - b) != 0 for p in partes):
            return None
        bf = abs(float(b))
        k = len(partes)
        cs = sorted((float(a) % bf, a) for a, _ in partes)
        if k == 1:
            return cs[0][1], b
        huecos = [cs[i + 1][0] - cs[i][0] for i in range(k - 1)]
        huecos.append(bf - cs[-1][0] + cs[0][0])
        if not all(abs(h - bf / k) < 1e-9 for h in huecos):
            return None
        a0 = cs[0][1]
        try:
            a0 = sp.simplify(a0 - sp.floor(a0 / b) * b)  # offset reducido
        except Exception:
            pass
        return a0, sp.simplify(b / k)
    except Exception:
        return None


def _fmt_lineal(a, b) -> str:
    b_txt = _fmt_expr(b)
    if isinstance(b, sp.Add):
        b_txt = f"({b_txt})"
    n_txt = "n" if b == 1 else f"{b_txt}n"
    if a == 0:
        return n_txt
    return f"{_fmt_expr(a)} + {n_txt}"


def _fmt_excluidos(c) -> str:
    """Texto del conjunto que se resta del dominio (puntos prohibidos)."""
    partes = list(c.args) if isinstance(c, sp.Union) else [c]
    lin = [_lineal_imageset(p) for p in partes]
    if all(l is not None for l in lin):
        fus = _fusionar_lineales(lin)
        if fus is not None:
            return "{" + _fmt_lineal(*fus) + " : n ∈ ℤ}"
        txt = " ∪ ".join("{" + _fmt_lineal(a, b) + " : n ∈ ℤ}" for a, b in lin)
        return f"({txt})" if len(lin) > 1 else txt
    txt = _fmt_conjunto(c)
    return f"({txt})" if isinstance(c, sp.Union) else txt


def _fmt_conjunto(s) -> str:
    if s == sp.S.Reals:
        return "ℝ"
    if s == sp.S.EmptySet:
        return "∅"
    if s == sp.S.Integers:
        return "ℤ"
    if isinstance(s, sp.Interval):
        izq = "(" if s.left_open or s.start.is_infinite else "["
        der = ")" if s.right_open or s.end.is_infinite else "]"
        return f"{izq}{_fmt_num(s.start)}, {_fmt_num(s.end)}{der}"
    if isinstance(s, sp.Union):
        return " ∪ ".join(_fmt_conjunto(a) for a in s.args)
    if isinstance(s, sp.Intersection):
        return " ∩ ".join(_fmt_conjunto(a) for a in s.args)
    if isinstance(s, sp.FiniteSet):
        try:
            elems = sorted(s.args, key=lambda a: float(a))
        except Exception:
            elems = list(s.args)
        return "{" + ", ".join(_fmt_num(a) for a in elems) + "}"
    if isinstance(s, sp.Complement):
        return f"{_fmt_conjunto(s.args[0])} \\ {_fmt_excluidos(s.args[1])}"
    if isinstance(s, sp.ImageSet):
        lam = s.lamda
        n = sp.Symbol("n")
        cuerpo = lam.expr.subs(lam.variables[0], n)
        return "{" + _fmt_expr(cuerpo) + " : n ∈ ℤ}"
    raise ValueError("Conjunto sin formato")


def _fmt_dominio(dom) -> str:
    if dom is None:
        return "Revisar en el gráfico"
    try:
        return _fmt_conjunto(dom)
    except Exception:
        return _fmt_expr(dom).replace("oo", "∞")


def _dominio_coincide(dom, fn, x_min: float, x_max: float) -> bool:
    """¿El dominio simbólico concuerda con dónde la función existe de verdad?

    sympy a veces devuelve dominios incompletos con funciones periódicas
    (por ejemplo ln(sen x) lo da solo en (0, π)). Se compara en 30 puntos.
    """
    for k in range(30):
        xv = x_min + (x_max - x_min) * (k + 0.5) / 30.0
        definida = _fn_segura(fn, xv) is not None
        if bool(dom.contains(sp.Float(xv, 15))) != definida:
            return False
    return True


def _dominio_numerico(fn, polos, bordes, x_min: float, x_max: float) -> str:
    """Dominio dentro de la ventana, deducido numéricamente."""
    cortes = _unicos([c for c in list(polos) + list(bordes) if x_min < c < x_max], 1e-9)
    fronteras = [x_min] + cortes + [x_max]
    tramos = []
    for a, b in zip(fronteras, fronteras[1:]):
        if b - a < 1e-9:
            continue
        if any(_fn_segura(fn, a + (b - a) * t) is not None for t in (0.25, 0.5, 0.75)):
            tramos.append(f"({_r(a)}, {_r(b)})")
    ventana = f"[{_r(x_min)}, {_r(x_max)}]"
    if not tramos:
        return f"No definida en {ventana}"
    txt = " ∪ ".join(tramos[:MAX_MOSTRAR]) + (" ∪ …" if len(tramos) > MAX_MOSTRAR else "")
    return f"{txt}\n(dentro de la ventana {ventana})"


def _detectar_simetria(fn) -> str:
    """Comparación numérica f(-t) vs f(t): rápida y sin riesgo de bloqueo."""
    muestras = [0.37, 0.91, 1.53, 2.29, 3.11, 3.77, 4.7, 5.3]
    pares = []
    for t in muestras:
        a, b = _fn_segura(fn, t), _fn_segura(fn, -t)
        if a is None and b is None:
            continue
        if (a is None) != (b is None):
            return "Ninguna"
        pares.append((a, b))
    if len(pares) < 3:
        return "Ninguna"

    def cerca(u, v):
        return abs(u - v) <= 1e-9 * (1 + abs(u) + abs(v))

    if all(cerca(b, a) for a, b in pares):
        return "Par (simétrica respecto al eje Y)"
    if all(cerca(b, -a) for a, b in pares):
        return "Impar (simétrica respecto al origen)"
    return "Ninguna"


def _paso_local(xc: float, vecinos) -> float:
    """Distancia para mirar a cada lado de xc sin alcanzar otro punto especial."""
    h = 1e-3 * max(1.0, abs(xc))
    distancias = [abs(xc - v) for v in vecinos if abs(xc - v) > 1e-9]
    if distancias:
        h = min(h, 0.4 * min(distancias))
    return h


def _clasificar_critico(fn_f1, fn_f2, xc: float, vecinos) -> str:
    # Criterio de la primera derivada: signo de f' a cada lado.
    h = _paso_local(xc, vecinos)
    izq, der = _fn_segura(fn_f1, xc - h), _fn_segura(fn_f1, xc + h)
    if izq is not None and der is not None and abs(izq) > 1e-15 and abs(der) > 1e-15:
        if izq > 0 > der:
            return "Máx"
        if izq < 0 < der:
            return "Mín"
        return "Ni máx ni mín"
    # Respaldo: criterio de la segunda derivada.
    c2 = _fn_segura(fn_f2, xc)
    if c2 is not None:
        if c2 < -1e-9:
            return "Máx"
        if c2 > 1e-9:
            return "Mín"
    return "Crítico"


def _es_inflexion(fn_f, fn_f2, xi: float, vecinos) -> bool:
    if _fn_segura(fn_f, xi) is None:
        return False
    h = _paso_local(xi, vecinos)
    izq, der = _fn_segura(fn_f2, xi - h), _fn_segura(fn_f2, xi + h)
    return izq is not None and der is not None and izq * der < 0


def _tramos_signo(fn_deriv, fn_f, ceros, cortes, x_min: float, x_max: float):
    """Intervalos donde fn_deriv es positiva / negativa.

    Los extremos de los tramos son los ceros de la derivada y los cortes
    (asíntotas y bordes del dominio). Un tramo nunca cruza un corte.
    """
    fronteras = _unicos(
        [x_min, x_max] + [c for c in list(ceros) + list(cortes) if x_min < c < x_max],
        1e-9,
    )

    def es_corte(p):
        return any(abs(p - c) < 1e-6 for c in cortes)

    segmentos = []
    for a, b in zip(fronteras, fronteras[1:]):
        signos = []
        for t in (0.25, 0.5, 0.75):
            m = a + (b - a) * t
            if _fn_segura(fn_f, m) is None:
                continue
            d = _fn_segura(fn_deriv, m)
            if d is None or abs(d) < 1e-12:
                continue
            signos.append(1 if d > 0 else -1)
        signo = (1 if sum(signos) > 0 else -1) if signos and sum(signos) != 0 else 0
        if signo == 0 and signos:
            signo = signos[len(signos) // 2]
        segmentos.append([a, b, signo])

    # Unir tramos vecinos del mismo signo si no los separa un corte
    # (por ejemplo, x³ es creciente en todo el intervalo aunque f'(0) = 0).
    unidos = []
    for seg in segmentos:
        if unidos and unidos[-1][2] == seg[2] and not es_corte(seg[0]):
            unidos[-1][1] = seg[1]
        else:
            unidos.append(seg)

    def texto(signo):
        tramos = [s for s in unidos if s[2] == signo]
        if not tramos:
            return "—"
        partes = [f"({_r(a)}, {_r(b)})" for a, b, _ in tramos[:MAX_MOSTRAR]]
        if len(tramos) > MAX_MOSTRAR:
            partes.append("…")
        return " ∪ ".join(partes)

    return texto(1), texto(-1)


def _crece_sin_limite(fn, c: float, lado: int) -> bool:
    """¿|f| crece sin cota al acercarse a c por el lado indicado (+1 / -1)?"""
    valores = []
    for k in range(2, 13):
        y = _fn_segura(fn, c + lado * 10.0 ** (-k))
        if y is None:
            return False
        valores.append(abs(y))
    return valores[-1] > 10 and all(v2 > v1 for v1, v2 in zip(valores, valores[1:]))


def _fmt_recta(m: float, b: float) -> str:
    if abs(m) < 1e-12:
        return f"y = {_r(b)}"
    pendiente = "" if abs(m - 1) < 1e-12 else ("-" if abs(m + 1) < 1e-12 else _r(m))
    txt = f"y = {pendiente}x"
    if abs(b) >= 0.005:
        txt += f" {'+' if b > 0 else '-'} {_r(abs(b))}"
    return txt


def _limite_finito(v) -> bool:
    """True solo si v es un número real finito.

    sympy devuelve AccumBounds(-1, 1) para lím sen(x) cuando x → ∞: dice que
    es "real" y "finito" pero NO es un número, y float() sobre él revienta.
    Una función periódica no tiene límite en ∞, así que no hay asíntota.
    """
    return (
        v is not None
        and isinstance(v, sp.Expr)
        and not isinstance(v, sp.AccumBounds)
        and v.is_number
        and v.is_real is True
        and v.is_finite is True
    )


def _detectar_asintotas(f, x, fn_f, polos, bordes, x_min, x_max, pres):
    # --- Verticales ---------------------------------------------------------
    candidatos = list(polos) + list(bordes)

    def desde_denominador():
        _, den = sp.fraction(sp.together(f))
        if not den.has(x):
            return []
        sol = sp.solveset(sp.Eq(den, 0), x, sp.Interval(x_min, x_max))
        if isinstance(sol, sp.FiniteSet):
            return [float(v) for v in sol if v.is_real]
        return []

    candidatos += pres.ejecutar(desde_denominador, 2.0, []) or []

    verticales = []
    for c in _unicos(candidatos, 1e-4):
        if not (x_min <= c <= x_max):
            continue
        if _crece_sin_limite(fn_f, c, -1) or _crece_sin_limite(fn_f, c, 1):
            verticales.append(c)

    # --- Horizontales y oblicuas -------------------------------------------
    otras = []  # (m, b, "+∞" / "-∞")
    for direccion, etiqueta in ((sp.oo, "+∞"), (-sp.oo, "-∞")):
        lim = pres.ejecutar(lambda d=direccion: sp.limit(f, x, d), 2.0)
        if _limite_finito(lim):
            otras.append((0.0, float(lim), etiqueta))
            continue
        m = pres.ejecutar(lambda d=direccion: sp.limit(f / x, x, d), 2.0)
        if not _limite_finito(m) or m == 0:
            continue
        b = pres.ejecutar(lambda d=direccion, mm=m: sp.limit(f - mm * x, x, d), 2.0)
        if _limite_finito(b):
            otras.append((float(m), float(b), etiqueta))

    lineas = [f"x = {_r(c)} (vertical)" for c in verticales]
    if len(otras) == 2 and abs(otras[0][0] - otras[1][0]) < 1e-9 and abs(otras[0][1] - otras[1][1]) < 1e-9:
        m, b, _ = otras[0]
        tipo = "horizontal" if abs(m) < 1e-12 else "oblicua"
        lineas.append(f"{_fmt_recta(m, b)} ({tipo})")
        otras = otras[:1]
    else:
        for m, b, etiqueta in otras:
            tipo = "horizontal" if abs(m) < 1e-12 else "oblicua"
            lineas.append(f"{_fmt_recta(m, b)} ({tipo}, x → {etiqueta})")

    texto = "\n".join(lineas) if lineas else "No detectadas"
    return texto, verticales, otras


# ---------------------------------------------------------------------------
# Paso a paso y trazado rápido
# ---------------------------------------------------------------------------

def _corto(expr, limite: int = 140) -> str:
    txt = _fmt_expr(expr)
    return txt if len(txt) <= limite else txt[: limite - 1] + "…"


def _lista(valores, vacio="ninguno") -> str:
    if not valores:
        return vacio
    return ", ".join(_r(v) for v in valores[:MAX_MOSTRAR]) + (" …" if len(valores) > MAX_MOSTRAR else "")


def _construir_pasos(
    f, f1, f2, dominio_txt, simetria_txt, y0, raices_x, xs_criticos,
    criticos, xs_f2, inflexiones, crece_txt, decrece_txt,
    arriba_txt, abajo_txt, asintotas_txt, x_min, x_max,
):
    """Lista de (titulo, texto) que explica cómo se obtiene cada propiedad."""
    rango = f"[{_r(x_min)}, {_r(x_max)}]"
    pasos = [
        ("1. La función", f"f(x) = {_corto(f)}"),
        (
            "2. Dominio",
            "Se buscan los valores de x donde f está definida: sin dividir "
            "entre cero, sin raíces pares de negativos y sin logaritmos de "
            f"números no positivos.\nResultado: {dominio_txt}",
        ),
        (
            "3. Simetría",
            "Se compara f(−x) con f(x). Si son iguales la función es par; "
            "si f(−x) = −f(x) es impar.\n"
            f"Resultado: {simetria_txt}",
        ),
        (
            "4. Interceptos",
            "Con el eje Y: se evalúa f(0). "
            + (f"Da {_r(y0)}." if y0 is not None else "No está definida en x = 0.")
            + f"\nCon el eje X: se resuelve f(x) = 0 dentro de {rango}. "
            f"Raíces: {_lista(raices_x)}.",
        ),
        (
            "5. Primera derivada",
            f"f′(x) = {_corto(f1)}\n"
            f"Se resuelve f′(x) = 0 y salen los puntos críticos: {_lista(xs_criticos)}.\n"
            "Si f′ > 0 la función crece y si f′ < 0 decrece.\n"
            f"Crece en: {crece_txt}\nDecrece en: {decrece_txt}",
        ),
    ]
    if criticos:
        detalle = "; ".join(f"x = {_r(a)}: {t}" for a, _b, t in criticos[:MAX_MOSTRAR])
        pasos.append((
            "6. Clasificar los puntos críticos",
            "Criterio de la primera derivada: si f′ pasa de + a − hay un "
            "máximo; de − a +, un mínimo; si no cambia de signo, no hay ninguno.\n"
            + detalle,
        ))
    pasos.append((
        "7. Segunda derivada",
        f"f″(x) = {_corto(f2)}\n"
        f"Se resuelve f″(x) = 0: {_lista(xs_f2)}. Solo son puntos de inflexión "
        "los que cambian el signo de f″.\n"
        f"Inflexiones: {', '.join('x = ' + _r(a) for a, _b in inflexiones[:MAX_MOSTRAR]) or 'ninguna'}.\n"
        f"Cóncava hacia arriba (f″ > 0): {arriba_txt}\n"
        f"Cóncava hacia abajo (f″ < 0): {abajo_txt}",
    ))
    pasos.append((
        "8. Asíntotas",
        "Verticales: puntos donde la función crece sin límite al acercarse "
        "por un lado. Horizontales y oblicuas: límites cuando x → ±∞ "
        "(m = lím f(x)/x y b = lím [f(x) − m·x]).\n" + asintotas_txt,
    ))
    return pasos


def crear_trazador(expr_str: str):
    """Devuelve trazar(x_min, x_max) -> {'puntos', 'cortes'}.

    Solo hace cálculo numérico: sirve para redibujar rápido al hacer zoom o
    arrastrar la gráfica sin repetir el análisis simbólico.
    """
    x, f = parsear_funcion(expr_str)
    fn_f = sp.lambdify(x, f, modules=["math"])

    def trazar(x_min: float, x_max: float):
        _, polos, bordes = _explorar(fn_f, x_min, x_max, 400)
        cortes = _unicos(list(polos) + list(bordes), 1e-9)
        return {
            "puntos": generar_puntos_seguros(fn_f, x_min, x_max, cortes),
            "cortes": cortes,
        }

    return trazar


# ---------------------------------------------------------------------------
# Análisis completo
# ---------------------------------------------------------------------------

def analizar_curva(
    expr_str: str,
    x_min: float = -6.0,
    x_max: float = 6.0,
    limite_seg: float = LIMITE_TOTAL_SEG,
):
    pres = _Presupuesto(limite_seg)
    x, f = parsear_funcion(expr_str)
    f1 = sp.diff(f, x)
    f2 = sp.diff(f1, x)
    fn_f = sp.lambdify(x, f, modules=["math"])
    fn_f1 = sp.lambdify(x, f1, modules=["math"])
    fn_f2 = sp.lambdify(x, f2, modules=["math"])

    # Función lineal (y = m·x + b): la derivada no depende de x
    lineal = None
    if not f1.free_symbols:
        try:
            lineal = (float(f1), float(f.subs(x, 0)))
        except Exception:
            lineal = None

    # 1. Dominio
    dom = pres.ejecutar(lambda: continuous_domain(f, x, sp.S.Reals), 3.0)
    dominio_txt = _fmt_dominio(dom)

    # 2. Simetría
    simetria_txt = _detectar_simetria(fn_f)

    # 3. Raíces, polos, bordes del dominio y asíntotas
    raices_x, polos, bordes = _buscar_ceros(f, x, fn_f, x_min, x_max, pres)
    if dom is not None and dom.has(sp.ImageSet):
        coincide = pres.ejecutar(lambda: _dominio_coincide(dom, fn_f, x_min, x_max), 3.0, False)
        if not coincide:
            dominio_txt = _dominio_numerico(fn_f, polos, bordes, x_min, x_max)
    if lineal is not None:
        asintotas_txt, verticales, otras = (
            "Ninguna (una recta no tiene asíntotas)", [], [],
        )
    else:
        asintotas_txt, verticales, otras = _detectar_asintotas(
            f, x, fn_f, polos, bordes, x_min, x_max, pres
        )
    cortes = _unicos(list(polos) + list(bordes) + list(verticales), 1e-6)
    puntos = generar_puntos_seguros(fn_f, x_min, x_max, cortes)

    # 4. Interceptos
    lineas_cortes = []
    if raices_x:
        lineas_cortes.append(
            "X: ≈ " + ", ".join(_r(v) for v in raices_x[:MAX_MOSTRAR])
            + (" …" if len(raices_x) > MAX_MOSTRAR else "")
        )
    y0 = _fn_segura(fn_f, 0.0)
    if y0 is not None and abs(y0) < 1e6:
        lineas_cortes.append(f"Y: (0, {_r(y0)})")
    interceptos_txt = "\n".join(lineas_cortes) if lineas_cortes else "No determinados"

    # 5. Puntos críticos (criterio de la primera derivada)
    xs_criticos, _, _ = _buscar_ceros(f1, x, fn_f1, x_min, x_max, pres)
    criticos = []
    for xc in xs_criticos:
        yc = _fn_segura(fn_f, xc)
        if yc is None or abs(yc) >= 1e6:
            continue
        tipo = _clasificar_critico(fn_f1, fn_f2, xc, xs_criticos + cortes)
        criticos.append((xc, yc, tipo))

    # 6. Puntos de inflexión (f'' debe cambiar de signo)
    xs_f2, _, _ = _buscar_ceros(f2, x, fn_f2, x_min, x_max, pres)
    inflexiones = []
    for xi in xs_f2:
        if _es_inflexion(fn_f, fn_f2, xi, xs_f2 + cortes):
            yi = _fn_segura(fn_f, xi)
            if yi is not None and abs(yi) < 1e6:
                inflexiones.append((xi, yi))

    # 7. Monotonía y concavidad (cortadas en asíntotas y bordes del dominio)
    crece_txt, decrece_txt = _tramos_signo(fn_f1, fn_f, xs_criticos, cortes, x_min, x_max)
    arriba_txt, abajo_txt = _tramos_signo(fn_f2, fn_f, xs_f2, cortes, x_min, x_max)
 
    criticos_txt = " ; ".join(f"{t} ({_r(a)}, {_r(b)})" for a, b, t in criticos[:MAX_MOSTRAR])
    if len(criticos) > MAX_MOSTRAR:
        criticos_txt += " ; …"
    inflexion_txt = ", ".join(f"({_r(a)}, {_r(b)})" for a, b in inflexiones[:MAX_MOSTRAR])
    if len(inflexiones) > MAX_MOSTRAR:
        inflexion_txt += ", …"

    pasos = _construir_pasos(
        f, f1, f2, dominio_txt, simetria_txt, y0, raices_x, xs_criticos,
        criticos, xs_f2, inflexiones, crece_txt, decrece_txt,
        arriba_txt, abajo_txt, asintotas_txt, x_min, x_max,
    )

    pendiente_txt = ""
    if lineal is not None:
        m, b = lineal
        angulo = math.degrees(math.atan(m))
        pendiente_txt = (
            f"Recta {_fmt_recta(m, b)}\n"
            f"Pendiente m = {_r(m)} (ángulo {_r(angulo, 1)}°)\n"
        )
        pasos.insert(5, (
            "Pendiente de la recta",
            f"La derivada es constante: f′(x) = {_r(m)}. Esa es la pendiente: "
            f"por cada unidad que avanza x, y {'sube' if m > 0 else 'baja' if m < 0 else 'no cambia'}"
            f"{'' if m == 0 else ' ' + _r(abs(m))}. Ordenada en el origen: b = {_r(b)}.",
        ))

    return {
        "puntos": puntos,
        "pasos": pasos,
        "dominio": dominio_txt,
        "simetria": simetria_txt,
        "interceptos": interceptos_txt,
        "monotonia": f"{pendiente_txt}Creciente: {crece_txt}\nDecreciente: {decrece_txt}",
        "concavidad": f"Cóncava arriba: {arriba_txt}\nCóncava abajo: {abajo_txt}",
        "criticos": criticos_txt or "No determinados",
        "inflexion": inflexion_txt or "No determinados",
        "asintotas": asintotas_txt,
        # Datos para marcar en la gráfica
        "marcas": {
            "criticos": criticos,
            "inflexion": inflexiones,
            "verticales": verticales,
            "otras": otras,
            "lineal": lineal,
            "y_origen": y0 if (y0 is not None and abs(y0) < 1e6) else None,
        },
    }
