# Descoberta de vagas em múltiplas fontes

O LinkedIn continua disponível. O VagaFlow também pode consultar as listas
públicas de vagas de empresas que usam Greenhouse, Lever e Ashby. Essa leitura
não transmite currículo ou dados do candidato; candidaturas seguem o fluxo
normal de triagem, versão de currículo e confirmação do portal.

## Configuração

Adicione empresas cujas páginas de carreira você quer acompanhar em
`search.ats_boards` no seu `config.yaml` local. A chave é o identificador da
página de carreiras; o valor é o nome exibido no funil:

```yaml
search:
  linkedin_enabled: true
  auto_discover_ats_boards: true
  ats_excluded_boards:
    lever: [agregador_lento]
  ats_boards:
    greenhouse:
      empresaexemplo: Empresa Exemplo
    lever:
      outraempresa: Outra Empresa
    ashby:
      startupdemo: Startup Demo
```

Para atualizar apenas essas listas, sem login no LinkedIn nem candidatura:

```text
linkedin-apply ats-find
```

O resultado informa quantas páginas responderam, quantas falharam e quantas
vagas passaram pelo filtro em cada uma. Se todas falharem, o comando retorna
erro em vez de apresentar zero vagas como se a busca tivesse terminado bem.
Para também pontuar a aderência das vagas ATS ainda não avaliadas, use
`linkedin-apply ats-find --score`. Essa opção usa o currículo local e o LLM
configurado e pode marcar vagas como aprovadas se `auto_approve_on_score` estiver
ativo. Ela não envia candidaturas.

O comando `find` continua a pesquisar LinkedIn e inclui os boards configurados.
Com `auto_discover_ats_boards: true`, ele também reaproveita os identificadores
de Greenhouse, Lever e Ashby presentes nas URLs já registradas no funil local.
Essa opção usa apenas o histórico local e consulta listas públicas; não envia
dados do candidato. Deixe `false` para acompanhar apenas os boards explícitos.
Use `ats_excluded_boards` para ignorar páginas agregadoras ou lentas.
As vagas entram no banco com fonte `ats_greenhouse`, `ats_lever` ou `ats_ashby`.
O identificador do anúncio e a URL canônica evitam contar o mesmo anúncio duas
vezes quando ele aparece em mais de um link. Um mesmo cargo em vagas distintas
da empresa continua separado.

## Descobrir novas empresas com busca booleana

```text
linkedin-apply search-queries --days 7
```

Esse comando monta pesquisas pequenas por família de cargo, região e grupos de
ATS. Elas incluem Gupy, InHire, Sólides, Pandapé, Vagas.com, Greenhouse, Lever,
Ashby, Workable, Workday e SmartRecruiters. O comando **gera links de pesquisa**;
ele não coleta resultados do Google automaticamente. Ao achar uma nova empresa,
confira a vaga no portal e acrescente o identificador do board à configuração.

O filtro `after:` e a opção “última semana” podem refletir atualização ou
indexação. Confirme a data, localidade, regime, requisitos e a disponibilidade
do botão de candidatura na página original. Greenhouse publica `updated_at`,
que não é necessariamente a data de abertura; Lever pode omitir a data.
Ashby fornece `publishedAt` quando preenchido. O VagaFlow não inventa uma data
quando o ATS não a fornece. Quando Greenhouse ou Ashby fornecem a data de
publicação, o filtro `search.date_posted` (`past-24h`, `past-week`,
`past-month` ou `any`) também se aplica ao feed. Vagas sem data confiável
continuam elegíveis e precisam de verificação na página original.

## Fontes e limites

- [Greenhouse Job Board API](https://docs.greenhouse.io/job-board.html): lista
  pública; a descrição completa é obtida apenas para vagas que passam pelo
  filtro inicial. O envio de candidatura exige credenciais do empregador.
- [Lever Postings API](https://github.com/lever/postings-api): lista pública
  paginada; os campos incluem modalidade e descrição quando presentes.
- [Ashby Public Job Postings API](https://developers.ashbyhq.com/docs/public-job-posting-api):
  vagas publicadas e listadas, com modalidade e data de publicação quando
  informadas.
- [Google: operadores de busca](https://support.google.com/websearch/answer/2466433):
  `site:`, aspas, exclusões e datas ajudam a descobrir páginas, mas não
  demonstram que uma vaga continua aberta.

Os projetos [StillOpen](https://github.com/Druvo/stillopen) e
[open-apply](https://github.com/SpaceCorps/open-apply) inspiraram a separação
entre descoberta de vagas, validação da página e registro de candidatura. O
VagaFlow mantém sua regra de contar um envio novo apenas com comprovante.
