# Contribuindo com o `simut-sdk`

Obrigado pelo interesse em contribuir! Este repositório segue a disciplina de engenharia do projeto SIMUT.

Contribuições valem para o [escopo de suporte](README.md#escopo-de-suporte): firmware simut-pro v3.0.4-pro ou mais novo e o ambiente Ubuntu Server + Tomcat 11 + Java 21 + PostgreSQL. Falha de segurança não vai em issue pública: veja o [`SECURITY.md`](SECURITY.md#reportando-vulnerabilidades).

## Fluxo de contribuição

1. **Discuta ou reproduza:** para correções de bug, escreva primeiro um teste que falhe reproduzindo o problema (no simulador ou na suíte Java/Python).
2. **Mantenha o contrato sincronizado:** qualquer mudança de rota, payload ou erro precisa refletir em:
   - [`openapi/simut-api.yaml`](openapi/simut-api.yaml)
   - [`simulator/simut_sim.py`](simulator/simut_sim.py)
   - [`java/`](java/README.md)
3. **Zero dependências no SDK Java:** mantenha o código de produção em `java/src/main/java` restrito à biblioteca padrão do JDK (`--release 17`) para evitar conflitos no Tomcat 11.
4. **Valide tudo localmente antes de abrir PR,** com JDK 21, Maven, `uv` (para `ruff`/`mypy` em versão fixa), Node.js 20+ e as dependências de `tools/requirements-ci.txt` instalados (no Ubuntu, `sudo apt install openjdk-21-jdk maven` e `python3 -m pip install -r tools/requirements-ci.txt`; sem JDK 21, `uv` ou Node.js, a rodada reprova):
   ```bash
   python3 tools/ci_local.py
   ```
5. **Uso de agentes de IA:** contribuições assistidas por IA são bem-vindas, desde que revisadas pelo autor e aprovadas por todos os portões em `tools/ci_local.py`.

## Padrão de commits

- Mensagens em inglês no formato `tipo(escopo): descrição` (ex.: `fix(java): reject non-latin1 passwords before hashing`).
- Quando afirmar números (tamanho de artefato, contagem de testes), inclua a medição observada após a última edição.
