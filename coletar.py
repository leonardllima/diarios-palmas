#!/usr/bin/env python3
"""
Robô coletor do Diário Oficial do Município de Palmas/TO.

- Lê a lista paginada de edições (https://diariooficial.palmas.to.gov.br/todos-diarios/?page=N)
- Baixa apenas as edições (e suplementos) que ainda não existem em dados/edicoes/
- Extrai o texto página por página (pdftotext) e salva em JSON
- Reconstrói dados/indice.json

Variáveis de ambiente:
  DATA_INICIO   AAAA-MM-DD  — não coleta edições anteriores a esta data (padrão 2026-03-01)
  MAX_NOVOS     inteiro     — máximo de arquivos novos por execução (padrão 400)
  MAX_PAGINAS   inteiro     — máximo de páginas da listagem a percorrer (padrão 400)
"""
import json, os, re, shutil, subprocess, sys, tempfile, time, unicodedata
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://diariooficial.palmas.to.gov.br"
LISTA = BASE + "/todos-diarios/?page={n}"
RAIZ = Path(__file__).resolve().parent
DADOS = RAIZ / "dados"
EDICOES = DADOS / "edicoes"

DATA_INICIO = date.fromisoformat(os.environ.get("DATA_INICIO") or "2026-03-01")
MAX_NOVOS = int(os.environ.get("MAX_NOVOS") or 400)
MAX_PAGINAS = int(os.environ.get("MAX_PAGINAS") or 400)

MESES = {m: i for i, m in enumerate(
    ["janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho",
     "agosto", "setembro", "outubro", "novembro", "dezembro"], 1)}
RE_EDICAO = re.compile(r"(\d{1,5})\s*[ªa]\s*Edi[çc][ãa]o\s+de\s+(\d{1,2})\s+de\s+([A-Za-zÀ-ÿ]+)\s+de\s+(\d{4})", re.I)

CA = True  # caminho do pacote de certificados, se for preciso completar a cadeia
S = requests.Session()
S.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9",
})


def preparar_certificados():
    """
    O servidor do Diário não envia o certificado intermediário da cadeia HTTPS
    (navegadores completam sozinhos; Python/curl não). Se a verificação falhar,
    busca o intermediário pelo endereço indicado no próprio certificado (AIA)
    e monta um pacote = autoridades confiáveis do certifi + intermediário(s).
    A verificação continua ativa: a cadeia precisa terminar numa raiz confiável.
    """
    try:
        S.get(BASE + "/", timeout=60)
        return
    except requests.exceptions.SSLError:
        pass
    except requests.RequestException:
        return  # outro problema; as tentativas normais tratam
    import socket, ssl
    import certifi
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    from cryptography.hazmat.primitives.serialization.pkcs7 import load_der_pkcs7_certificates
    from cryptography.x509.oid import AuthorityInformationAccessOID, ExtensionOID

    from urllib.parse import urlsplit
    u = urlsplit(BASE)
    host, porta = u.hostname, u.port or 443
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # só para LER o certificado do site
    with socket.create_connection((host, porta), timeout=60) as s, ctx.wrap_socket(s, server_hostname=host) as t:
        cert = x509.load_der_x509_certificate(t.getpeercert(binary_form=True))

    intermediarios = []
    for _ in range(3):
        try:
            aia = cert.extensions.get_extension_for_oid(ExtensionOID.AUTHORITY_INFORMATION_ACCESS).value
        except x509.ExtensionNotFound:
            break
        urls = [d.access_location.value for d in aia if d.access_method == AuthorityInformationAccessOID.CA_ISSUERS]
        if not urls:
            break
        bruto = requests.get(urls[0], timeout=60).content
        try:
            cert = x509.load_der_x509_certificate(bruto)
        except ValueError:
            try:
                cert = x509.load_pem_x509_certificate(bruto)
            except ValueError:
                cert = load_der_pkcs7_certificates(bruto)[0]
        if cert.issuer == cert.subject:
            break  # raiz: nunca é adicionada; precisa já ser confiável
        intermediarios.append(cert.public_bytes(Encoding.PEM).decode())

    if not intermediarios:
        print("Aviso: falha de certificado e nenhum intermediário encontrado.", flush=True)
        return
    pacote = Path(tempfile.gettempdir()) / "diarios-palmas-ca.pem"
    pacote.write_text(Path(certifi.where()).read_text() + "\n" + "\n".join(intermediarios))
    global CA
    CA = str(pacote)
    S.get(BASE + "/", timeout=60, verify=CA)  # confirma; se falhar, a exceção aparece no registro
    print(f"Cadeia de certificados completada com {len(intermediarios)} intermediário(s).", flush=True)


def sem_acento(s):
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()


def baixar(url, tentativas=6, binario=False):
    """GET com tentativas e espera crescente (o site às vezes não responde)."""
    erro = None
    for i in range(tentativas):
        try:
            r = S.get(url, timeout=90, verify=CA)
            if r.status_code == 200:
                return r.content if binario else r.text
            erro = f"HTTP {r.status_code}"
        except requests.RequestException as e:
            erro = str(e)
        espera = min(120, 5 * 2 ** i)
        print(f"  ! {url} falhou ({erro}); nova tentativa em {espera}s", flush=True)
        time.sleep(espera)
    raise RuntimeError(f"não foi possível baixar {url}: {erro}")


def parece_arquivo(a, href):
    h = href.lower()
    t = a.get_text(" ", strip=True).lower()
    return (".pdf" in h or "/media/" in h or "download" in h or "baixar" in t or t == "pdf")


def ler_listagem(html):
    """Retorna {edicao: {'data': date, 'arquivos': [url, ...]}} na ordem em que aparecem."""
    soup = BeautifulSoup(html, "html.parser")
    grupos = {}
    for a in soup.find_all("a", href=True):
        href = urljoin(BASE + "/", a["href"].strip())
        if not href.startswith(BASE) or not parece_arquivo(a, href):
            continue
        # sobe na árvore até achar o bloco com exatamente um cabeçalho "NNNNª Edição de ..."
        no, m = a, None
        for _ in range(7):
            no = no.parent
            if no is None:
                break
            achados = RE_EDICAO.findall(no.get_text(" ", strip=True))
            if len(achados) == 1:
                m = achados[0]
                break
            if len(achados) > 1:
                break
        if not m:
            continue
        ed, dia, mes, ano = m
        mes_n = MESES.get(sem_acento(mes))
        if not mes_n:
            continue
        g = grupos.setdefault(int(ed), {"data": date(int(ano), mes_n, int(dia)), "principal": None, "sup": set()})
        if eh_suplemento(a, href):
            g["sup"].add(href)
        elif g["principal"] is None:
            g["principal"] = href
    # arquivos: principal primeiro, suplementos em ordem estável
    for g in grupos.values():
        sups = sorted(u for u in g["sup"] if u != g["principal"])
        g["arquivos"] = ([g["principal"]] if g["principal"] else [None]) + sups
    return grupos


def eh_suplemento(a, href):
    if "suplemento" in href.lower():
        return True
    # texto logo antes do link ("Suplemento 01 baixar")
    anteriores = []
    for s in a.find_all_previous(string=True, limit=4):
        anteriores.append(sem_acento(s))
    if any("suplemento" in s and "diario" not in s for s in anteriores[:2]):
        return True
    # lista lateral "últimos Suplementos"
    titulo = a.find_previous(["h1", "h2", "h3", "h4", "h5"])
    return bool(titulo and "suplemento" in sem_acento(titulo.get_text(" ", strip=True)))


LIMITE_MEMORIA_MB = int(os.environ.get("LIMITE_MEMORIA_MB") or 1200)


def _pdfminer_isolado(pdf_path, saida_json):
    """Roda no processo filho, com limite de memória: se estourar, só o filho morre."""
    try:
        import resource
        lim = LIMITE_MEMORIA_MB * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (lim, lim))
    except Exception:
        pass  # Windows não tem resource; segue sem limite
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer
    paginas = []
    for layout in extract_pages(pdf_path, caching=False):
        paginas.append("".join(e.get_text() for e in layout if isinstance(e, LTTextContainer)))
    Path(saida_json).write_text(json.dumps(paginas, ensure_ascii=False), "utf-8")


def _pdfium(pdf_path):
    """Alternativa leve (biblioteca do Chrome): usada se o pdfminer não der conta do arquivo."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf_path)
    paginas = []
    try:
        for i in range(len(doc)):
            pg = doc[i]
            tp = pg.get_textpage()
            paginas.append(tp.get_text_range())
            tp.close()
            pg.close()
    finally:
        doc.close()
    return paginas


def extrair_texto(pdf_bytes):
    """
    Texto por página. Ordem de tentativa:
    1) pdftotext (poppler), se instalado;
    2) pdfminer.six num processo separado com limite de memória (melhor ordem de leitura em colunas);
    3) pdfium, se o pdfminer falhar ou estourar a memória.
    """
    limpar = lambda t: re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", t.replace("\r", "\n"))).strip()
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "d.pdf"
        p.write_bytes(pdf_bytes)
        paginas = None
        if shutil.which("pdftotext"):
            out = Path(d) / "d.txt"
            r = subprocess.run(["pdftotext", "-enc", "UTF-8", str(p), str(out)], capture_output=True)
            if r.returncode == 0:
                paginas = out.read_text("utf-8", errors="replace").split("\f")
                if paginas and not paginas[-1].strip():
                    paginas.pop()
        if paginas is None:
            saida = Path(d) / "paginas.json"
            r = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--extrair", str(p), str(saida)],
                               capture_output=True, text=True, timeout=900)
            if r.returncode == 0 and saida.exists():
                paginas = json.loads(saida.read_text("utf-8"))
            else:
                print(f"    (pdfminer não deu conta deste arquivo; usando pdfium)", flush=True)
                paginas = _pdfium(str(p))
    return [limpar(x) for x in paginas]


def salvar_indice():
    itens = []
    for f in sorted(EDICOES.glob("*.json")):
        d = json.loads(f.read_text("utf-8"))
        itens.append({k: d.get(k) for k in ("id", "edicao", "data", "tipo", "url", "total_paginas", "caracteres", "escaneado")})
    # mais recente primeiro; dentro da mesma edição, a principal antes dos suplementos
    itens.sort(key=lambda x: (x["data"], x["edicao"], "-S" not in x["id"], x["id"]), reverse=True)
    (DADOS / "indice.json").write_text(json.dumps({
        "atualizado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data_inicio": DATA_INICIO.isoformat(),
        "total": len(itens),
        "edicoes": itens,
    }, ensure_ascii=False, indent=1), "utf-8")
    return len(itens)


def main():
    EDICOES.mkdir(parents=True, exist_ok=True)
    print(f"Coletando edições desde {DATA_INICIO.isoformat()}", flush=True)
    preparar_certificados()

    # 1) percorre a listagem até passar da data inicial
    pendentes = []
    for n in range(1, MAX_PAGINAS + 1):
        html = baixar(LISTA.format(n=n))
        grupos = ler_listagem(html)
        if not grupos:
            if n == 1:
                print("Nenhuma edição reconhecida na primeira página da listagem. Diagnóstico:")
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True)[:80]:
                    print("  link:", a.get_text(" ", strip=True)[:60], "->", a["href"][:120])
                print(soup.get_text(" ", strip=True)[:2500])
                sys.exit(1)
            break
        for ed, g in sorted(grupos.items(), reverse=True):
            if g["data"] < DATA_INICIO:
                continue
            for i, url in enumerate(g["arquivos"]):
                if not url:
                    continue
                id_ = str(ed) if i == 0 else f"{ed}-S{i}"
                if not (EDICOES / f"{id_}.json").exists():
                    pendentes.append((id_, ed, g["data"], "Edição" if i == 0 else f"Suplemento {i}", url))
        if min(g["data"] for g in grupos.values()) < DATA_INICIO:
            break
        time.sleep(1)

    print(f"{len(pendentes)} arquivo(s) novo(s) a baixar", flush=True)

    # 2) baixa e extrai só o que falta
    novos = 0
    for id_, ed, dt, tipo, url in pendentes[:MAX_NOVOS]:
        try:
            pdf = baixar(url, binario=True)
            if not pdf.startswith(b"%PDF"):
                print(f"  ! {id_}: o link não devolveu um PDF ({url})")
                continue
            paginas = extrair_texto(pdf)
        except Exception as e:  # segue para os próximos; tenta de novo na próxima execução
            print(f"  ! {id_}: {e}")
            continue
        chars = sum(len(p) for p in paginas)
        doc = {
            "id": id_, "edicao": ed, "data": dt.isoformat(), "tipo": tipo, "url": url,
            "total_paginas": len(paginas), "caracteres": chars,
            "escaneado": chars < 50 * max(1, len(paginas)),
            "coletado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "paginas": paginas,
        }
        (EDICOES / f"{id_}.json").write_text(json.dumps(doc, ensure_ascii=False), "utf-8")
        novos += 1
        print(f"  + {id_} ({dt.isoformat()}, {len(paginas)} páginas)", flush=True)
        time.sleep(1)

    total = salvar_indice()
    print(f"Concluído: {novos} novo(s); {total} arquivo(s) no acervo.")
    if len(pendentes) > MAX_NOVOS:
        print(f"Ainda faltam {len(pendentes) - MAX_NOVOS}; serão baixados na próxima execução.")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--extrair":
        _pdfminer_isolado(sys.argv[2], sys.argv[3])
    else:
        main()
