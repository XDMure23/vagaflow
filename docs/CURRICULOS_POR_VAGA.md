# Currículos por vaga: ATS, leitura humana e histórico

## Objetivo

Cada candidatura deve ter um currículo identificável e verificável. Os dois
modelos LaTeX em `profile/ats/` são a fonte factual inicial. Uma adaptação por
vaga destaca experiências relevantes sem inventar competências, datas, resultados
ou profundidade técnica. Nenhum formato garante aprovação pelo ATS; a pontuação
depende do anúncio e dos filtros usados pela empresa.

## Método para cada vaga

1. Salvar o anúncio completo no cadastro da vaga. Identificar cargo, local,
   modalidade, requisitos obrigatórios e termos usados pela empresa.
2. Escolher `coordenador` ou `gerente`. Procurar versões anteriores parecidas
   com `resume-repo similar`; usar uma delas somente se o novo anúncio justificar.
3. Criar o rascunho com `resume-repo prepare`. O arquivo `REVIEW.md` ao lado do
   `.tex` guarda o anúncio e orienta a revisão.
4. Adaptar o título, o resumo, a ordem dos resultados, os tópicos de experiência
   e as competências. Preservar cargos, datas, formação, contato e métricas
   confirmadas. Distinguir experiência prática de liderança ou acompanhamento.
5. Conferir o currículo para ATS e para pessoas: uma coluna, títulos simples,
   palavras-chave naturais, resultados claros, duas páginas, fonte legível e
   nenhum bloco de texto repetido ou lista de ferramentas sem contexto.
6. Publicar a versão. O comando compila o LaTeX, confere o PDF, cria uma versão
   imutável no Git local e associa seu identificador à vaga no banco de dados.
7. Enviar apenas a cópia com nome descritivo associada à vaga. Após a confirmação de candidatura,
   registrar o comprovante e o status. O banco preserva a versão do currículo
   efetivamente escolhida para envio.

Neste projeto, `require_job_resume_version: true` bloqueia o envio automático
de uma vaga sem versão LaTeX publicada. Isso evita que o PDF genérico do cargo
substitua silenciosamente a adaptação. O preparo inicial pode ser automático;
o ajuste do texto ao anúncio ainda deve ser feito pelo Codex a partir dos fatos
verificados antes de publicar. A ferramenta não inventa experiências para
preencher requisitos de uma vaga.

## Comandos

No diretório do projeto, com o ambiente Python ativo:

```powershell
linkedin-apply resume-repo init
linkedin-apply resume-repo sync-bases  # quando os modelos canônicos mudarem
linkedin-apply resume-repo pending     # vagas abertas sem currículo adaptado
linkedin-apply resume-repo similar JOB_ID --role coordenador
linkedin-apply resume-repo prepare JOB_ID --role coordenador
# Editar o resume.tex criado e conferir o REVIEW.md da vaga.
linkedin-apply resume-repo publish JOB_ID --note "priorizei infraestrutura e gestão de serviços"
linkedin-apply resume-repo upload-path JOB_ID  # PDF com nome pronto para anexar
linkedin-apply resume-repo list
```

Para partir de uma versão anterior:

```powershell
linkedin-apply resume-repo prepare JOB_ID --role coordenador --from-version VERSAO
```

Para registrar um anúncio externo que ainda não entrou no banco:

```powershell
linkedin-apply resume-repo register --company "Empresa" --title "Coordenador de TI" --url "https://exemplo.com/vaga" --location "São Paulo" --description-file anuncio.txt
```

O compilador Tectonic deve estar no `PATH` ou indicado por `TECTONIC_PATH` no
ambiente local. A publicação exige texto selecionável, cargo exato, contato
igual ao modelo verificado, duas páginas e conteúdo com pelo menos 80% da
extensão do modelo. Ela rejeita tabelas, múltiplas colunas e imagens no LaTeX.
Essas verificações não substituem a leitura final da aparência e dos fatos.

## Repositório e privacidade

`data/resume_repository/` é um Git **local e independente**, sem remoto
configurado. Ele contém os modelos, o `.tex`, o PDF e um `manifest.json` para
cada versão publicada. O manifesto registra vaga, empresa, cargo, URL, versão
anterior utilizada, observação da adaptação e hashes dos arquivos. O diretório
`data/` é ignorado pelo Git do aplicativo; portanto, nomes, telefone e demais
dados do currículo não entram por acidente no repositório público de código.

O arquivo `drafts/` fica fora dos commits até a publicação. Uma versão
publicada não é sobrescrita: mudanças geram outro identificador e outro
commit. Antes do envio, o aplicativo confere o hash do PDF e o vínculo com a
vaga. Se o arquivo faltar ou tiver sido alterado, a candidatura fica pendente.
O arquivo interno mantém o nome `resume.pdf` para o histórico de versões. Para
anexar, o aplicativo cria em `data/resume_uploads/` uma cópia com nome do
candidato, empresa, cargo e identificador da versão. O conteúdo dessa cópia é
idêntico ao PDF publicado; o nome do anexo deixa de ser `resume.pdf`.

Para consultar o histórico completo:

```powershell
git -C data/resume_repository log --oneline
```

Só adicione um remoto a esse repositório se decidir usar um destino privado e
revisar os dados pessoais que serão sincronizados.

## Critérios editoriais

- **ATS:** cargo procurado escrito claramente, seções reconhecíveis,
  competências presentes no anúncio somente quando comprovadas, PDF com texto
  extraível e contato correto.
- **Recrutador:** resumo curto com posicionamento, progressão profissional,
  exemplos de escopo, resultados verificáveis e hierarquia visual clara.
- **Fidelidade:** não elevar conhecimento básico a experiência avançada;
  esclarecer atuação em GCP, AWS, Linux e outras ferramentas quando a vaga
  exigir profundidade específica.
- **Reutilização:** aproveitar uma versão anterior apenas quando os requisitos
  forem próximos; atualizar a descrição da vaga, ordem dos argumentos e
  contexto da empresa antes de publicar novamente.
