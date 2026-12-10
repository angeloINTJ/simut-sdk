# simut-sdk

Kit open-source de integração para servidores que se comunicam com aparelhos **SIMUT** ([`angeloINTJ/simut`](https://github.com/angeloINTJ/simut)).

> **Novo por aqui?** Leia o **[Manual de Uso e Integração (`docs/MANUAL.md`)](docs/MANUAL.md)** para o guia passo a passo com Tomcat 11, Java 21, PostgreSQL, React, Simulador e OpenAPI, e copie o **[backend de exemplo (`examples/tomcat11-postgresql/`)](examples/tomcat11-postgresql/README.md)**, que roda nesse ambiente.

O projeto reúne contrato de API, simulador local e biblioteca cliente para reduzir a curva de aprendizado e encapsular as particularidades da API REST de microcontrolador do SIMUT (autenticação em dois passos com SHA-256 em Latin-1, limite de 3 sessões, serialização de requisições por aparelho, `rejected` dentro de HTTP `200`, `503 Display in use` e reinícios ao provisionar/renomear sensores).

## Foco da integração

- **Gestão de usuários:** criação, remoção, reset de senha (com entrega única em `creds`), máscara de permissões por bits e definição/remoção de PIN do painel respeitando a política ativa (`pin_min`, `pin_max`, `pin_kb`, `pin_alpha`).
- **Troca de senha:** suporte ao fluxo obrigatório (`/api/force_chpass`) e voluntário (`/api/login_chpass`), tratando automaticamente a diferença entre HTTP (SHA-256 hex em Latin-1) e HTTPS (texto puro UTF-8).
- **Sensores, alarmes e manutenção:** leitura de slots e leituras em tempo real, renomeação segura de sensores (`name` sem alterar `hwId`, com espera de reboot e reconexão), além de edição ao vivo de limites de alarme e janelas de manutenção.
- **Equalização Servidor ↔ Display:** uso do cabeçalho `X-SIMUT-Cfg` (CRC-32 da configuração) e da 2ª linha de alarmes para manter o estado do servidor sincronizado com o que o display exibe.

## Estrutura do repositório

| Diretório / Arquivo | Papel |
|---|---|
| [`openapi/`](openapi/README.md) | Contrato OpenAPI 3.1 (YAML) + validador local |
| [`simulator/`](simulator/README.md) | Simulador local do SIMUT (Python stdlib + Docker) para desenvolvimento e testes sem placa física |
| [`java/`](java/README.md) | SDK em Java sem dependências externas (Java 17+ bytecode, pronto para Java 21 / Tomcat 11) |
| [`examples/`](examples/tomcat11-postgresql/README.md) | Backend de exemplo no ambiente suportado (Tomcat 11, Java 21, PostgreSQL): webhooks, equalização e API para o React, provado ponta a ponta por `run_e2e.py` |
| [`lab/`](lab/README.md) | Laboratório local: painel web e servidor Java de demonstração que usam o SDK contra dois simuladores, sem Tomcat, banco ou placa |
| [`tools/`](tools/ci_local.py) | Portões de qualidade locais, testes de mutação, paridade SHA-256 e `ci_local.py` |
| [`docs/`](docs/README.md) | Índice de documentação (*Living* / *Snapshot*) e registro de verificações ([`VERIFICATION.md`](docs/VERIFICATION.md)) |

## Validação local (CI completo)

```bash
python3 tools/ci_local.py
```

Os portões rodam com um JDK 21, o Java do ambiente suportado: o `ci_local.py` procura um em `SIMUT_JDK21_HOME`, `JAVA_HOME`, no `javac` do `PATH`, em `/usr/lib/jvm`, no SDKMAN e em `~/.local/opt`, e sem ele a rodada reprova (no Ubuntu, `sudo apt install openjdk-21-jdk`).

## Governança e Licença

- Regras de desenvolvimento: [`AGENTS.md`](AGENTS.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`SECURITY.md`](SECURITY.md) · [`CHANGELOG.md`](CHANGELOG.md)
- Distribuído sob a licença [MIT](LICENSE).
