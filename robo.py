"""Robô do EMI’Stá em cartaz: varre a internet atrás de oportunidades de teatro e avisa no iPhone.

Etapas: ler as fontes > filtrar > abrir a página > achar o prazo > juntar repetidos > avisar.
Roda sozinho no GitHub Actions. Para ver sem avisar: python robo.py --teste
"""
import hashlib
import html
import json
import os
import re
import sys
import tempfile
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from urllib.robotparser import RobotFileParser

import feedparser
import requests
from bs4 import BeautifulSoup

PASTA = Path(__file__).resolve().parent
DADOS, VISTOS = PASTA / "dados.json", PASTA / "vistos.json"
AGENTE = "EmistaEmCartazRobo/1.0 (uso pessoal; leitor de editais de teatro)"
BRASILIA = timezone(timedelta(hours=-3))
AGORA = datetime.now(BRASILIA)
HOJE = AGORA.date()
LIMITE_PAGINA = 3_000_000
VERSAO = "4"                        # mude para o robô reler tudo o que já viu
LEMBRAR_FALTANDO = (3, 1)          # dias antes do prazo
TRABALHOS = {"Atuação", "Produção"}
DIAS_VAGA = 15                      # vaga sem prazo some depois disso
SEM_VALOR = "Pagamento não informado"  # avisa mesmo assim, dizendo isso no texto

http = requests.Session()
http.headers["User-Agent"] = AGENTE

MESES = {m: i for i, m in enumerate(
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split(), 1)}
TEATRO = re.compile(r"\bth?eatr\w*|\bdramaturg\w*|\bmonologos?\b|\besquetes?\b|\bcenas curtas\b|\bartes cenicas\b|\bpecas curtas\b")
CHAMADA = re.compile(r"\binscri\w+|\binscrev\w+|\bchamamento\b|\bconvocatoria\b|\baudic(?:ao|oes)\b|\bcredenciamento\b")
# Sem prazo, só entra se o próprio título disser que é uma chamada.
TITULO_DE_CHAMADA = re.compile(CHAMADA.pattern + r"|\bedita(?:l|is)\b|\bselecao\b|\bseleciona\w*|\bvagas?\b|\bconcurso\b|\bcursos?\b|\boficinas?\b|\bresidencias?\b")
FORA = re.compile(
    r"\bingressos?\b|\bresultados?\b|\bselecionou\b|\bcontempl(?:ou|ad[oa]s?)\b|\bpremiou\b|\bselecionad[oa]s\b|\bvencedor\w*|\bsortead[oa]s\b|\baprovad[oa]s\b|\bclassificad[oa]s\b|\bhabilitad[oa]s\b|"
    r"\binscricoes encerradas\b|\bencerra(?:m|ram)? (?:as )?inscricoes\b|\bjurados?\b")
TELA = re.compile(r"\bcinema\b|\baudiovisual\b")          # só entra se for vaga
_ATUA = r"\bfigura(?:cao|ntes?)\b|\bcasting\b|\bmarcacao de cena\b|\belenco\b|\bator(?:es)?\b|\batriz(?:es)?\b|\baudic(?:ao|oes)\b"
_PROD = (r"\bprodutor\w*|\bassistente (?:tecnic\w+(?:\(a\))? )?de (?:producao|direcao|palco|cenografia|figurino|iluminacao)\b|"
         r"\b(?:tecnic|operador|supervisor|coordenador)\S*[^.]{0,20}\b(?:palco|iluminacao|luz|som|producao)\b|\bcontrarregra\b|"
         r"\bcenotecnic\w*|\bcamareir\w*|\bdire(?:tor|cao) de cena\b|\bfigurinista\b|\bcenograf\w*|\biluminador\w*|\bproducao (?:cultural|teatral|executiva)\b")
ATUACAO, PRODUCAO = re.compile(_ATUA), re.compile(_PROD)
OFERTA = re.compile(r"\bvagas?\b|\bcadastros?\b|\bselecao\b|\btestes? (?:de|para)\b|\baudic(?:ao|oes)\b|\bcasting\b|\bfiguracao\b|\bmarcacao de cena\b|"
                    r"\b(?:busca|procura|contrata|convoca|recruta|seleciona)\w*\b[^.]{0,60}(?:" + _ATUA + "|" + _PROD + ")")
SETOR = re.compile(r"\bth?eatr\w*|\btv\b|\btelevis\w+|\bseries?\b|\bnovelas?\b|\bstreaming\b|\bespetacul\w+|\bmusica(?:l|is)\b|\bpalco\b|"
                   r"\bcenic\w+|\bfilmes?\b|\blonga\b|\bcurta\b|\bcinema\b|\baudiovisual\b|\bproducao cultural\b")
DATA = (r"(?P<d>\d{1,2})[ºo°]?\s*(?:(?:de\s+|/\s*)(?P<mes>" + "|".join(MESES) + r")(?:\s+de\s+(?P<a1>20\d\d))?"
        r"|/(?P<m>\d{1,2})(?:/(?P<a2>20\d\d|\d\d))?)(?!\d)")
GENERICAS = set("""a o as os e de do da dos das em no na nos nas para por com ate um uma ao aos todo toda pais brasil
inscricoes inscricao abertas aberta aberto abre abrem abriu prorrogadas prorroga prorrogado prorrogacao seguem segue
ultimos dias prazo festival festivais mostra concurso edital editais selecao teatro teatral teatrais artes cenicas
cenas curtas espetaculos espetaculo grupos grupo companhias artistas nacional estadual municipal projeto projetos
programa chamamento publico publica convocatoria propostas artisticas participar recebe estao edicao novo nova
cultura secretaria prefeitura ja retorna oficinas primeira dramaturgia estudantil pecas sao paulo rio janeiro
figuracao figurantes elenco casting audicao audicoes atores atrizes ator atriz remunerada remunerado serie novela musical vaga vagas""".split())


# ---------- texto ----------
def simples(t):
    """Minúsculas, sem acento e com espaços normais: facilita comparar."""
    t = unicodedata.normalize("NFD", t or "").replace("º", "o").replace("°", "o")
    return re.sub(r"\s+", " ", "".join(c for c in t if unicodedata.category(c) != "Mn")).lower().strip()


def limpar(t):
    return re.sub(r"\s+", " ", BeautifulSoup(html.unescape(t or ""), "html.parser").get_text(" ")).strip()


def montar_data(m, publicado):
    dia, mes = int(m["d"]), MESES.get(m["mes"]) if m["mes"] else int(m["m"])
    ano = m["a1"] or m["a2"]
    try:
        if ano:
            return date(int(ano) + (2000 if len(ano) == 2 else 0), mes, dia)
        if not publicado:
            return None                     # sem ano e sem data da notícia: não adivinhar
        d = date(publicado.year, mes, dia)
        return d if d >= publicado else date(publicado.year + 1, mes, dia)
    except ValueError:
        return None


def achar_prazo(texto, publicado):
    """Devolve (data, certeza). Só aceita data na mesma frase que fala de inscrição."""
    t = simples(texto)
    achadas = []
    for frase in re.split(r"(?<=[a-z0-9)])[.!?;]\s+(?=[a-z])|\s\|\s", t):
        if not (CHAMADA.search(frase) or re.search(r"\b(?:participar|candidatar(?:-se)?)\s+ate\b|\bprazo\b[^.]{0,30}\bate\b|\b(?:material|envi(?:e|ar|em)|candidat\w+|cadastros?)\b[^.]{0,40}\bate\b", frase)):
            continue
        # "de 3 de novembro a 19 de fevereiro": vale a segunda data
        periodo = [montar_data(m, publicado) for m in re.finditer(r"\binscri\w+[^.]{0,60}?(?:\bde\s+)?\b" + re.sub(r"\?P<\w+>", "?:", DATA) + r"[^.]{0,12}?\s(?:a|ate)\s+(?:o dia\s+)?" + DATA, frase)]
        if any(periodo):
            achadas += periodo
            continue
        for gatilho in re.finditer(r"\bate\b|\bencerra\w*|\btermina\w*|\bprorrogad\w*|\bprazo\b", frase):
            m = re.search(DATA, frase[gatilho.end():gatilho.end() + 60])
            # "até 5 minutos ... em 3 de maio": só vale se não houver outro assunto no meio
            if m and not re.search(r"\bminutos\b|\br\$|\bfestival\b|\bevento\b|\brealizad", frase[gatilho.end():gatilho.end() + m.start()]):
                achadas.append(montar_data(m, publicado))
    achadas = [d for d in achadas if d]
    if not achadas:
        return None, "nao_informado"
    unicas = list(dict.fromkeys(achadas))
    escolhida = max(unicas) if "prorrog" in t else unicas[0]
    futuras = [d for d in unicas if d >= HOJE]
    if escolhida < HOJE and futuras and publicado and publicado >= HOJE - timedelta(days=15):
        escolhida = min(futuras)            # lista com vários prazos: vale o próximo, com aviso para conferir
    return escolhida, "encontrado" if len(unicas) == 1 else "conferir"


def vaga(titulo, texto, etiquetas=()):
    """Devolve "Atuação" ou "Produção" se for oferta de trabalho em teatro, TV ou cinema."""
    t = simples(titulo)
    if re.search(r"\bcursos?\b|\bworkshop\b|\bpalestra\b|\baulas?\b|\boficina de (?!selecao)", t):
        return None
    mural = any(re.search(r"\bvagas?\b|\btrabalhos?\b|\btestes\b", simples(e)) for e in etiquetas)
    if not (mural or OFERTA.search(t)) or not SETOR.search(t + " " + simples(texto)[:3000]):
        return None
    return "Atuação" if ATUACAO.search(t) else "Produção" if PRODUCAO.search(t) else None


NAO_PAGO = re.compile(r"\bnao remunerad\w+|\bsem (?:remuneracao|cache)\b|\b(?:trabalho|vaga|atuacao|participacao) voluntari[oa]\b|\bnao ha (?:remuneracao|cache)\b|\bcolaborativ[oa] e sem\b|\bpermuta\b")
PAGO = re.compile(r"\bremunerad[oa]s?\b|\bremuneracao\b(?!:? nao)|\bcaches?\b(?!:? nao)|\bsalarios?\b(?!:? nao)|r\$ ?\d|\bclt\b|\bc\.l\.t\b|\bpj\b|\bbolsa[- ]auxilio\b")


def pagamento(texto):
    """"Remunerado", SEM_VALOR ou None (não pago)."""
    t = simples(texto)
    if NAO_PAGO.search(t):
        return None
    return "Remunerado" if PAGO.search(t) else SEM_VALOR


def trabalho_passou(titulo, texto, publicado):
    """Vaga sem prazo: se todas as datas citadas já passaram, o trabalho acabou."""
    datas = [montar_data(m, publicado) for m in re.finditer(DATA, simples(titulo) + " . " + simples(texto)[:1500])]
    datas = [d for d in datas if d]
    return bool(datas) and max(datas) < HOJE


def tipo_de(titulo, texto):
    t = simples(titulo)
    for nome, padrao in (("Dramaturgia", r"dramaturg|texto teatral"), ("Atuação", r"audic|elenco|\bator\b|atores|atriz"),
                         ("Festival", r"festival|mostra|cenas curtas|esquete|\bfest\w+"),
                         ("Oficina", r"oficina|curso|residencia|formacao|\baulas?\b")):
        if re.search(padrao, t):
            return nome
    return "Festival" if re.search(r"festival de teatro|mostra de teatro", simples(texto)[:600]) else "Edital"


def interessa(titulo, texto):
    t, inicio = simples(titulo), simples(texto)[:1500]
    if FORA.search(t):
        return False
    fala_de_teatro = (TEATRO.search(t) or len(TEATRO.findall(inicio)) >= 2
                      or CHAMADA.search(t) and TEATRO.search(inicio[:600]))
    return bool(fala_de_teatro and CHAMADA.search(t + " " + inicio))


def nomes(titulo):
    """Palavras que identificam o evento, como {'sao', 'mateus'}."""
    return {p for p in re.findall(r"[a-z]{3,}", simples(titulo)) if p not in GENERICAS}


# ---------- internet ----------
_robots = {}


def baixar(url, tipo=None):
    r = http.get(url, timeout=(10, 25), stream=True)
    r.raise_for_status()
    if tipo and tipo not in r.headers.get("Content-Type", ""):
        raise ValueError("formato inesperado")
    corpo = b""
    for parte in r.iter_content(65536):
        corpo += parte
        if len(corpo) > LIMITE_PAGINA:
            raise ValueError("página grande demais")
    return corpo


def permitido(url):
    """Respeita o robots.txt de cada site."""
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in _robots:
        rp = RobotFileParser()
        try:
            r = http.get(base + "/robots.txt", timeout=10)
            if r.status_code in (401, 403) or r.status_code >= 500:
                rp.disallow_all = True
            else:
                rp.parse(r.text.splitlines() if r.ok else [])
        except requests.RequestException:
            rp.disallow_all = True
        _robots[base] = rp
    return _robots[base].can_fetch(AGENTE, url)


def ler_pagina(url):
    """Texto principal da notícia e a data de publicação, se houver."""
    if not permitido(url):
        return "", None
    s = BeautifulSoup(baixar(url, "html"), "html.parser")
    meta = lambda **k: (s.find("meta", attrs=k) or {}).get("content", "")
    publicado = None
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)", meta(property="article:published_time"))
    if m:
        publicado = date(*map(int, m.groups()))
    descricao = meta(property="og:description") or meta(name="description")
    for lixo in s(["script", "style", "nav", "footer", "aside", "header", "form", "noscript"]):
        lixo.decompose()
    corpo = s.find("article") or s.find("main") or s.body or s
    texto = " . ".join(p for p in (limpar(str(e)) for e in corpo.find_all(["h1", "h2", "h3", "p", "li"])) if p)
    return (descricao + " . " + texto)[:20000], publicado


def data_do_feed(e):
    t = e.get("published_parsed") or e.get("updated_parsed")
    return date(*t[:3]) if t else None


def ler_feed(nome, url, especializada=False):
    f = feedparser.parse(baixar(url))
    if not f.entries and (f.bozo or not f.version):
        raise ValueError("não parece um feed")
    for e in f.entries:
        link = e.get("link", "")
        p = urlparse(link)
        if p.netloc.endswith("google.com") and p.path == "/url":      # Alertas do Google
            q = parse_qs(p.query)
            link = (q.get("url") or q.get("q") or [""])[0]
        dominio = urlparse(link).netloc
        da_merda = dominio == "merda.substack.com" and "/p/" in link
        completo = e.content[0].value if e.get("content") else ""
        resumo = limpar(e.get("summary", ""))
        yield {"titulo": limpar(e.get("title", "")), "link": link,
               "fonte": "Merda! Artes Cênicas" if da_merda else nome,
               "publicado": data_do_feed(e), "resumo": resumo, "etiquetas": [x.get("term") or "" for x in e.get("tags", [])],
               "texto": limpar(completo) if len(completo) > 600 else "", "especializada": especializada or da_merda}


def ler_gdelt(consulta):
    for tentativa in range(3):
        r = http.get("https://api.gdeltproject.org/api/v2/doc/doc", timeout=(15, 90), params={
            "query": consulta, "mode": "artlist", "format": "json", "timespan": "3d", "maxrecords": 75, "sort": "datedesc"})
        if r.status_code != 429:
            break
        time.sleep(20 * (tentativa + 1))   # pediu para esperar: esperamos
    r.raise_for_status()
    for a in r.json().get("articles", []):
        d = a.get("seendate", "")[:8]
        yield {"titulo": limpar(a.get("title", "")), "link": a.get("url", ""), "fonte": a.get("domain", "Notícia"),
               "publicado": datetime.strptime(d, "%Y%m%d").date() if d else None,
               "resumo": "", "texto": "", "especializada": False}


def fontes():
    cfg = json.loads((PASTA / "fontes.json").read_text(encoding="utf-8"))
    for f in cfg["feeds"]:
        yield f["nome"], lambda f=f: ler_feed(f["nome"], f["url"], f.get("especializada", False))
    for i, url in enumerate(re.findall(r"https?://\S+", os.environ.get("ALERTAS", "")), 1):
        yield f"Alerta do Google {i}", lambda url=url: ler_feed("Alerta do Google", url)
    for i, q in enumerate(cfg["gdelt"], 1):
        def busca(q=q, i=i):
            if i > 1:
                time.sleep(6)      # o serviço pede uma pausa entre consultas
            return ler_gdelt(q)
        yield f"Notícias do mundo {i}", busca


# ---------- fichas ----------
class Descarte(Exception):
    """A notícia não serve; o texto explica por quê."""



def analisar(c):
    """Transforma uma notícia em ficha. Levanta Descarte se não servir."""
    if not c["titulo"] or not c["link"].startswith(("http://", "https://")) or FORA.search(simples(c["titulo"])):
        raise Descarte("não é chamada aberta")
    texto, publicado = c["texto"], c["publicado"]
    if not texto:
        t = simples(c["titulo"])
        if not (TEATRO.search(t + " " + simples(c["resumo"])) or CHAMADA.search(t) or OFERTA.search(t)):
            raise Descarte("não fala de teatro")
        try:
            texto, na_pagina = ler_pagina(c["link"])
            publicado = na_pagina or publicado
        except (requests.RequestException, ValueError) as erro:
            c["nao_abriu"] = True
            print(f"  não abri {urlparse(c['link']).netloc}: {type(erro).__name__}")
    completo = f"{c['titulo']} . {c['resumo']} . {texto}"
    trabalho = vaga(c["titulo"], f"{c['resumo']} . {texto}", c.get("etiquetas", ()))
    if TELA.search(simples(c["titulo"])) and not trabalho:
        raise Descarte("cinema, sem vaga")
    if not trabalho and not interessa(c["titulo"], f"{c['resumo']} . {texto}"):
        raise Descarte("não fala de teatro com inscrição")

    prazo, certeza = None, "nao_informado"
    if c["especializada"]:                                  # a newsletter põe o prazo no subtítulo
        m = re.search(r"\bate\b.{0,12}?" + DATA, simples(c["resumo"]))
        if m:
            prazo, certeza = montar_data(m, publicado), "encontrado"
    if not prazo:
        prazo, certeza = achar_prazo(completo, publicado)
    if prazo and (prazo < HOJE or prazo > HOJE + timedelta(days=400)):
        raise Descarte(f"prazo {prazo:%d/%m/%Y}")
    if trabalho and not prazo:
        if not publicado or publicado < HOJE - timedelta(days=DIAS_VAGA):
            raise Descarte("vaga antiga e sem prazo")
        if trabalho_passou(c["titulo"], texto, publicado):
            raise Descarte("trabalho já aconteceu")
    if not prazo and not trabalho and not TITULO_DE_CHAMADA.search(simples(c["titulo"])):
        raise Descarte("notícia, não chamada")
    if not prazo and (not publicado or publicado < HOJE - timedelta(days=30)):
        raise Descarte("antiga e sem prazo")

    t = simples(completo)
    if not trabalho and tipo_de(c["titulo"], completo) == "Oficina":
        raise Descarte("oficina ou curso")
    if trabalho and not pagamento(completo):
        raise Descarte("trabalho não remunerado")
    detalhes = []
    if re.search(r"inscri\w+[^.]{0,80}\bgratuit", t):
        detalhes.append("Inscrição gratuita")
    if re.search(r"todo o (?:brasil|pais|territorio nacional)|territorio nacional|ambito nacional", t):
        detalhes.append("Aceita todo o Brasil")
    if trabalho:
        detalhes.append(pagamento(completo))
    return {"id": hashlib.sha256(c["link"].encode()).hexdigest()[:12], "titulo": c["titulo"][:180],
            "tipo": trabalho or tipo_de(c["titulo"], completo), "prazo": prazo.isoformat() if prazo else None, "certeza": certeza,
            "detalhes": detalhes, "links": [{"fonte": c["fonte"] if c["fonte"] != "Alerta do Google"
                                             else urlparse(c["link"]).netloc.removeprefix("www."), "url": c["link"]}],
            "achado_em": AGORA.isoformat(timespec="minutes"), "avisado": False, "lembretes": [],
            "_texto": t[:3000], "_prorrogado": "prorrog" in t}


def mesmo_evento(nova, velha):
    if nova["links"][0]["url"] in [l["url"] for l in velha["links"]]:
        return True
    if "Produção" in (nova["tipo"], velha["tipo"]):          # vagas do mesmo lugar são parecidas: exigir título quase igual
        x, y = (set(re.findall(r"[a-z]{3,}", simples(f["titulo"]))) for f in (nova, velha))
        return nova["tipo"] == velha["tipo"] and len(x & y) >= 0.7 * len(x | y) and (nova["prazo"] == velha["prazo"] or not nova["prazo"] or not velha["prazo"])
    a, b = nomes(nova["titulo"]), nomes(velha["titulo"])
    comuns = a & b
    parecido = bool(comuns) and len(comuns) >= 0.6 * min(len(a), len(b))
    if nova["prazo"] and nova["prazo"] == velha["prazo"]:
        citado = lambda x, t: bool(x) and all(re.search(rf"\b{p}\b", t) for p in x)
        return parecido or citado(b, nova["_texto"]) or citado(a, velha.get("_texto", ""))
    igual = bool(comuns) and (a <= b or b <= a) and nova["tipo"] == velha["tipo"]
    return igual and (not nova["prazo"] or not velha["prazo"] or nova["_prorrogado"])


def juntar(fichas, nova):
    """Junta repetidos. Devolve 'nova', 'prorrogada' ou 'repetida'."""
    for f in fichas:
        if not mesmo_evento(nova, f):
            continue
        if all(l["url"] != nova["links"][0]["url"] for l in f["links"]):
            f["links"].append(nova["links"][0])
        f["detalhes"] = list(dict.fromkeys(f["detalhes"] + nova["detalhes"]))
        if "Remunerado" in f["detalhes"] and SEM_VALOR in f["detalhes"]:
            f["detalhes"].remove(SEM_VALOR)
        antes = f["prazo"]
        if nova["prazo"] and (not antes or nova["prazo"] > antes):
            f.update(prazo=nova["prazo"], certeza=nova["certeza"], lembretes=[])
            if antes:
                f["prazo_antigo"] = antes
                return "prorrogada", f
        return "repetida", f
    fichas.append(nova)
    return "nova", nova


# ---------- avisos ----------
def dia_mes(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} de {'janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro'.split()[d.month - 1]}"


def montar_avisos(fichas, prorrogadas):
    """Lista de (aviso, função que marca como enviado)."""
    avisos = []
    novas = [f for f in fichas if not f["avisado"]]

    def marcar_novas(lista):
        return lambda: [f.update(avisado=True) for f in lista]
    if len(novas) > 3:                                      # muita coisa: um aviso só
        nomes_ = ", ".join(f["titulo"] for f in novas[:2])
        avisos.append(({"titulo": f"{len(novas)} oportunidades novas", "texto": f"{nomes_[:120]} e mais.", "url": "/"}, marcar_novas(novas)))
    else:
        for f in novas:
            quando = f"Inscrições até {dia_mes(f['prazo'])}." if f["prazo"] else "Prazo a conferir na publicação."
            avisos.append(({"titulo": f["titulo"], "texto": " ".join([quando] + [d + "." for d in f["detalhes"]]), "url": f"/?ficha={f['id']}"}, marcar_novas([f])))
    for f in prorrogadas:
        if f["avisado"]:
            avisos.append(({"titulo": "Prazo prorrogado", "texto": f"{f['titulo']}: agora até {dia_mes(f['prazo'])}.", "url": f"/?ficha={f['id']}"}, lambda: None))

    acabando = []
    for f in fichas:
        if f["prazo"] and f["avisado"]:
            falta = (date.fromisoformat(f["prazo"]) - HOJE).days
            marco = next((n for n in sorted(LEMBRAR_FALTANDO) if 0 <= falta <= n), None)
            achado = datetime.fromisoformat(f["achado_em"]).date()
            if marco is not None and marco not in f["lembretes"] and achado < HOJE:
                acabando.append((f, marco, falta))
    if acabando:
        f, _, falta = min(acabando, key=lambda x: x[2])
        prazo = "hoje" if falta == 0 else "amanhã" if falta == 1 else f"em {falta} dias"
        texto = f"{f['titulo']}: termina {prazo}." + (f" E mais {len(acabando) - 1} perto do prazo." if len(acabando) > 1 else "")
        avisos.append(({"titulo": "Prazo acabando", "texto": texto, "url": f"/?ficha={f['id']}" if len(acabando) == 1 else "/"},
                       lambda: [x["lembretes"].append(n) for x, n, _ in acabando]))
    return avisos


def enviar(avisos):
    """Envia os avisos. Devolve False se algum falhou (o robô tenta de novo na próxima)."""
    faltando = [n for n in ("CHAVE_PRIVADA", "CELULAR", "CONTATO") if not os.environ.get(n, "").strip()]
    if faltando:
        print("AVISOS DESLIGADOS. Falta cadastrar no GitHub:", ", ".join(faltando))
        return False
    from pywebpush import WebPushException, webpush
    try:
        celular = json.loads(os.environ["CELULAR"])
    except ValueError:
        print("O segredo CELULAR não está igual ao conteúdo de celular.json.")
        return False
    with tempfile.TemporaryDirectory() as pasta:
        chave = Path(pasta) / "chave.pem"
        chave.write_text(os.environ["CHAVE_PRIVADA"].strip() + "\n")
        for aviso, marcar in avisos:
            try:
                webpush(subscription_info=celular, data=json.dumps(aviso, ensure_ascii=False).encode(),
                        vapid_private_key=str(chave), ttl=43200, timeout=20,
                        vapid_claims={"sub": "mailto:" + os.environ["CONTATO"].strip()})
                marcar()
            except WebPushException as e:
                codigo = e.response.status_code if e.response is not None else "sem resposta"
                print(f"O aviso não saiu (código {codigo}).", "Reative os avisos no app e atualize o segredo CELULAR." if codigo in (404, 410) else "")
                return False
            except Exception as e:      # sem detalhes: o registro do GitHub é público
                print("O aviso não saiu:", type(e).__name__, "- confira os segredos no GitHub.")
                return False
    print(f"{len(avisos)} aviso(s) enviado(s).")
    return True


def carregar(arquivo, padrao):
    return json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else padrao


def main():
    teste = "--teste" in sys.argv
    dados = carregar(DADOS, {"fichas": []})
    vistos = carregar(VISTOS, {})
    fichas = []
    for f in dados["fichas"]:
        f["tipo"] = "Atuação" if f["tipo"] == "Audição" else f["tipo"]
        dias = DIAS_VAGA if f["tipo"] in TRABALHOS else 45
        recente = f["achado_em"][:10] >= (HOJE - timedelta(days=dias)).isoformat()
        chamada = f["tipo"] in TRABALHOS or TITULO_DE_CHAMADA.search(simples(f["titulo"]))
        if FORA.search(simples(f["titulo"])) or f["tipo"] == "Oficina":
            continue
        if f["prazo"] >= HOJE.isoformat() if f["prazo"] else recente and chamada:
            fichas.append(f)
    situacao, prorrogadas, contagem = [], [], {"nova": 0, "prorrogada": 0, "repetida": 0}
    for nome, ler in fontes():
        try:
            candidatas = list(ler())
            situacao.append({"nome": nome, "ok": True})
        except Exception as erro:       # uma fonte fora do ar não derruba as outras
            codigo = getattr(getattr(erro, "response", None), "status_code", "")
            print(f"[falhou] {nome}: {type(erro).__name__} {codigo}")
            situacao.append({"nome": nome, "ok": False})
            continue
        aproveitadas = 0
        for c in candidatas:
            marca = hashlib.sha256((VERSAO + c["link"]).encode()).hexdigest()[:16]
            if marca in vistos:
                continue
            vistos[marca] = HOJE.isoformat()
            try:
                nova = analisar(c)
            except Descarte as motivo:
                print(f"  - fora ({motivo}): {c['titulo'][:90]}")
                if c.get("nao_abriu"):
                    vistos.pop(marca, None)     # tenta abrir de novo na próxima
                continue
            except Exception as erro:
                print(f"  não entendi uma página: {type(erro).__name__}")
                continue
            if nova:
                resultado, f = juntar(fichas, nova)
                contagem[resultado] += 1
                aproveitadas += 1
                if resultado == "prorrogada" and f not in prorrogadas:
                    prorrogadas.append(f)
        print(f"[ok] {nome}: {len(candidatas)} lidas, {aproveitadas} aproveitadas")
    print("Resultado:", contagem)

    avisos = montar_avisos(fichas, prorrogadas)
    if teste:
        for a, _ in avisos:
            print("AVISARIA:", a["titulo"], "|", a["texto"])
        for f in fichas:
            print("-", f["tipo"], "|", f["titulo"], "|", f["prazo"], f["certeza"], "|", f["detalhes"], len(f["links"]), "link(s)")
        return
    enviado = enviar(avisos) if avisos else True
    for f in fichas:
        f.pop("_texto", None), f.pop("_prorrogado", None)
    fichas.sort(key=lambda f: f["achado_em"], reverse=True)
    limite = (HOJE - timedelta(days=180)).isoformat()
    funcionou = any(s["ok"] for s in situacao)
    DADOS.write_text(json.dumps({"varredura": AGORA.isoformat(timespec="minutes") if funcionou else dados.get("varredura"),
                                 "fontes": situacao, "fichas": fichas}, ensure_ascii=False, indent=1), encoding="utf-8")
    VISTOS.write_text(json.dumps({k: v for k, v in vistos.items() if v >= limite}, indent=0), encoding="utf-8")
    if not enviado or not funcionou:
        sys.exit(1)      # o GitHub manda um e-mail quando dá erro


if __name__ == "__main__":
    main()
