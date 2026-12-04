# VagaFlow: descoberta, evidência e acompanhamento

## Fonte de verdade e publicação

O repositório local privado é a base de trabalho. O repositório GitHub recebe
somente arquivos de código e documentação genérica escolhidos após testes e
`scripts/check_public_release.py`. Nunca copie `data/`, `profile/`, `.env`,
currículos, e-mails, sessões do navegador ou fatos do candidato para a cópia
pública.

## Descoberta de vagas

1. Feeds públicos Greenhouse, Lever e Ashby para empresas configuradas.
2. Busca opcional pela Brave Search API (`search.brave_enabled: true` e
   `BRAVE_SEARCH_API_KEY`), com consultas por cargo e domínio. Um resultado de
   busca só entra no banco depois de validar `JobPosting`, cargo e localidade.
3. Para páginas ATS sem descrição, leitura de JSON-LD por HTTP. O navegador é
   o último recurso. Domínios aceitos e limite de tamanho estão em
   `agent/discovery/jsonld.py`.

`search.use_employer_registry: true` ativa `employers.yaml`, um registro
comunitário de identificadores públicos. Ele começa vazio: cada entrada deve
ser verificada antes de ser adicionada. Resultados sem data confiável precisam
de conferência no portal. Filtros `site:` e data de indexação não comprovam
que a vaga está aberta.

## Currículo com evidência

`vagaflow facts import` propõe afirmações extraídas do currículo mestre em um
catálogo privado (`data/facts.json`). Elas começam **pendentes**; a pessoa
aprova, edita ou rejeita na interface. O trecho e a linha de origem ficam
preservados. Na página da vaga, cada bullet LaTeX pode ser vinculado a vários
fatos aprovados. O vínculo é invalidado quando o arquivo LaTeX muda.

`REQUIRE_FACT_EVIDENCE=true` ativa o bloqueio na publicação de novas versões
sem revisão de todos os bullets. O padrão inicial é `false` para permitir a
importação e revisão gradual dos currículos existentes. Antes de ativá-lo,
importe e aprove os fatos e revise as afirmações das vagas em andamento.
Essa verificação assegura rastreabilidade e revisão explícita; não comprova
automaticamente que a paráfrase preserva o significado, nem cobre todas as
frases fora dos bullets. A leitura humana continua necessária.

## Interface e funil

A tela inicial agrega pendências de e-mail, candidaturas bloqueadas e fatos em
uma fila. A lista de vagas mostra o estado operacional da candidatura separado
da etapa seletiva. O detalhe reúne recomendação, currículo e evidências,
histórico de e-mail e um kit de entrevista. O painel operacional anterior segue
em **Visão avançada**. O kit usa apenas fatos aprovados e lacunas registradas;
não transforma falta de evidência em experiência.

O relatório `vagaflow quality-report` conta vagas, envios e comprovantes.
Registros antigos marcados como enviados sem comprovante continuam separados.
Use o funil para medir convite e entrevista; não interprete score de aderência
como uma nota universal de ATS ou promessa de seleção.

## Integrações opcionais

`vagaflow prompt-only JOB_ID` exporta um prompt local para revisão manual com
os fatos aprovados. Defina `TRIAGE_LLM_MODEL=ollama/qwen3` (e, se necessário,
`TRIAGE_LLM_API_BASE`) para fazer apenas a pontuação inicial localmente;
`LLM_MODEL` permanece responsável pela geração. Ollama precisa estar em
execução e os modelos devem ser instalados pelo usuário. Compare tempo,
requisitos ausentes e falsos positivos com um conjunto de vagas já avaliadas
antes de adotar a triagem local em volume. Nenhuma economia ou ganho de
precisão é presumido. Ollama já é suportado pelo provedor de LLM existente;
nenhum perfil é enviado ao serviço Brave na descoberta. Para MCP somente
leitura, instale `.[mcp]` em Python 3.11+ e execute
`python -m agent.mcp_server`. As ferramentas expõem metadados de vaga e
contagens do funil; descrições de vagas são texto externo não confiável.
