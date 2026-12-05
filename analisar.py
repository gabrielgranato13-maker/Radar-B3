"""Baixa os indicadores das ações da B3 (Fundamentus), calcula Graham, Bazin e
Greenblatt e gera o site em site/index.html. Só usa a biblioteca padrão do Python."""
import json, math, re, sys, unicodedata, urllib.request
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

# ---------- Ajustes que você pode mudar ----------
LIQUIDEZ_MINIMA = 1_000_000   # R$ negociados por dia (média de 2 meses)
YIELD_BAZIN = 0.06            # dividend yield mínimo exigido por Bazin
DIVIDA_MAX_BAZIN = 1.0        # dívida bruta / patrimônio
# Greenblatt exclui financeiras e utilidades públicas. Lista pelas 4 letras do código (edite à vontade).
EXCLUIR_GREENBLATT = set("""ITUB ITSA BBDC BBAS SANB BPAC ABCB BRSR BMGB BPAN BEES BNBR BAZA PINE BMEB BSLI
BBSE CXSE PSSA IRBR WIZC B3SA CIEL BRAP
ELET AXIA CMIG CPLE CPFE EGIE ENGI ENEV EQTL TAEE TRPL ISAE ALUP AURE NEOE LIGT COCE CEEB CLSC GEPA REDE
EKTR ENMT EQPA CEBR RNEW AESB SRNA SBSP SAPR CSMG CASN CGAS CEGR""".split())

URL = "https://www.fundamentus.com.br/resultado.php"
PASTA = Path(__file__).parent

class Tabela(HTMLParser):
    def __init__(self):
        super().__init__(); self.dentro = False; self.linhas = []; self.linha = None; self.cel = None
    def handle_starttag(self, tag, attrs):
        if tag == "table" and dict(attrs).get("id") == "resultado": self.dentro = True
        elif self.dentro and tag == "tr": self.linha = []
        elif self.dentro and tag in ("td", "th") and self.linha is not None: self.cel = ""
    def handle_data(self, d):
        if self.cel is not None: self.cel += d
    def handle_endtag(self, tag):
        if tag == "table": self.dentro = False
        elif tag in ("td", "th") and self.cel is not None: self.linha.append(self.cel.strip()); self.cel = None
        elif tag == "tr" and self.linha is not None: self.linhas.append(self.linha); self.linha = None

def chave(txt):
    t = unicodedata.normalize("NFKD", txt).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9/]", "", t)

def numero(txt):
    pct = "%" in txt
    t = txt.replace("%", "").replace(".", "").replace(",", ".").strip()
    try: v = float(t)
    except ValueError: return None
    return v / 100 if pct else v

COLUNAS = {"papel": "papel", "cotacao": "cotacao", "p/l": "pl", "p/vp": "pvp", "divyield": "dy",
           "ev/ebit": "evebit", "roic": "roic", "liq2meses": "liq", "divbrut/patrim": "divpat"}

def ler(html):
    p = Tabela(); p.feed(html)
    if not p.linhas: raise SystemExit("Tabela não encontrada: o site pode ter mudado ou bloqueado o acesso.")
    cab = [chave(c) for c in p.linhas[0]]
    pos = {}
    for original, nome in COLUNAS.items():
        achou = [i for i, c in enumerate(cab) if c == original or (nome == "divpat" and c.startswith("divbr") and "pat" in c)]
        if not achou: raise SystemExit(f"Coluna '{original}' não encontrada. Colunas recebidas: {cab}")
        pos[nome] = achou[0]
    acoes = []
    for l in p.linhas[1:]:
        if len(l) != len(cab): continue
        a = {n: (l[i] if n == "papel" else numero(l[i])) for n, i in pos.items()}
        if all(a[n] is not None for n in a): acoes.append(a)
    return acoes

def analisar(acoes, liquidez=LIQUIDEZ_MINIMA):
    base = [dict(a) for a in acoes if a["cotacao"] > 0 and a["liq"] >= liquidez]
    for a in base:
        preco = a["cotacao"]
        lpa = preco / a["pl"] if a["pl"] else None
        vpa = preco / a["pvp"] if a["pvp"] else None
        a["graham"] = math.sqrt(22.5 * lpa * vpa) if lpa and vpa and lpa > 0 and vpa > 0 else None
        a["margem_graham"] = a["graham"] / preco - 1 if a["graham"] else None
        dpa = preco * a["dy"]
        a["bazin"] = dpa / YIELD_BAZIN if dpa > 0 else None
        a["margem_bazin"] = a["bazin"] / preco - 1 if a["bazin"] else None
        a["bazin_ok"] = bool(a["bazin"] and preco <= a["bazin"] and a["divpat"] <= DIVIDA_MAX_BAZIN and lpa and lpa > 0)
        a["magic"] = None
    # Greenblatt: uma ação por empresa (a mais líquida)
    melhor = {}
    for a in base:
        emp = a["papel"][:4]
        if emp in EXCLUIR_GREENBLATT or a["evebit"] <= 0 or a["roic"] <= 0: continue
        if emp not in melhor or a["liq"] > melhor[emp]["liq"]: melhor[emp] = a
    cand = list(melhor.values())
    for campo, ordem in (("r_ey", lambda a: a["evebit"]), ("r_roic", lambda a: -a["roic"])):
        for i, a in enumerate(sorted(cand, key=ordem), 1): a[campo] = i
    for i, a in enumerate(sorted(cand, key=lambda a: (a["r_ey"] + a["r_roic"], a["r_ey"])), 1): a["magic"] = i
    return base

def gerar(base, destino):
    agora = datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")
    modelo = (PASTA / "modelo.html").read_text(encoding="utf-8")
    dados = json.dumps(base).replace("<", "\\u003c")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(modelo.replace("__DATA__", agora).replace("__DADOS__", dados), encoding="utf-8")

def main():
    if len(sys.argv) > 1:  # usar um HTML salvo manualmente
        html = Path(sys.argv[1]).read_text(encoding="latin-1")
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=60).read().decode("latin-1")
    acoes = ler(html)
    if len(acoes) < 300: raise SystemExit(f"Só {len(acoes)} ações recebidas; site não atualizado por segurança.")
    base = analisar(acoes)
    gerar(base, PASTA / "site" / "index.html")
    print(f"Pronto: {len(base)} ações analisadas. Abra site/index.html")

if __name__ == "__main__": main()
