"""Prepara o app: junta a chave do teste com o endereço do seu repositório no GitHub."""
import re
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
antigo = next((p for p in (AQUI.parent / "teste-push", AQUI.parent.parent / "teste-push",
                           AQUI.parent.parent / "teste-push" / "teste-push") if (p / "site" / "config.js").exists()), None)
if not antigo:
    antigo = Path(input("Arraste a pasta teste-push para cá e aperte Enter: ").strip().strip("\"'& "))
arquivo = antigo / "site" / "config.js"
if not arquivo.exists():
    sys.exit("Não achei site/config.js nessa pasta. Escolha a teste-push que você usou no teste.")
chave = re.search(r'CHAVE_PUBLICA = "([\w-]{80,})"', arquivo.read_text(encoding="utf-8"))
if not chave:
    sys.exit("A pasta teste-push encontrada não tem a chave. Escolha a que você usou no teste.")
repo = input("Seu repositório no GitHub (exemplo: seunome/emista-em-cartaz): ").strip()
repo = re.sub(r"^https?://github\.com/|\.git$|/$", "", repo)
if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
    sys.exit("Formato inválido. Use usuario/repositorio.")
(AQUI / "site" / "config.js").write_text(
    f'self.CHAVE_PUBLICA = "{chave[1]}";\nself.REPOSITORIO = "{repo}";\n', encoding="utf-8")
print(f"""Pronto! Chave lida de: {antigo}

Conteúdo para os segredos do GitHub (abra no Bloco de Notas e copie tudo):
  CHAVE_PRIVADA  {antigo / 'chave_privada.pem'}
  CELULAR        {antigo / 'celular.json'}
  CONTATO        {antigo / 'contato.txt'}""")
