# Índice da Documentação (`docs/`)

Todo documento em `docs/` é classificado como **Living** ou **Snapshot**, seguindo o padrão do [`simut`](https://github.com/angeloINTJ/simut/blob/main/docs/README.md):

| Tipo | Significado | Se discordar do código |
|---|---|---|
| **Living** | Mantido em passo com o código atual | O documento está errado → corrigir |
| **Snapshot** | Registro verdadeiro na data/versão citada | O código evoluiu → documento permanece como registro histórico |

## Documentos

| Documento | Classificação | Descrição |
|---|---|---|
| [`MANUAL.md`](MANUAL.md) | **Living** | Manual completo de uso e integração (Tomcat 11, Java 21, PostgreSQL, React, Simulador e OpenAPI) |
| [`VERIFICATION.md`](VERIFICATION.md) | **Living** | Registro datado de verificações executadas, medições e separação explícita entre simulador e hardware físico |

## Guias dos módulos

- Visão geral: [`README.md`](../README.md)
- Regras para agentes e contribuidores: [`AGENTS.md`](../AGENTS.md), [`CONTRIBUTING.md`](../CONTRIBUTING.md)
- Segurança e modelo de ameaça: [`SECURITY.md`](../SECURITY.md)
- Contrato OpenAPI 3.1: [`openapi/README.md`](../openapi/README.md)
- Simulador local: [`simulator/README.md`](../simulator/README.md)
- SDK Java 21 / Tomcat 11: [`java/README.md`](../java/README.md)
- Laboratório local interativo: [`lab/README.md`](../lab/README.md)
