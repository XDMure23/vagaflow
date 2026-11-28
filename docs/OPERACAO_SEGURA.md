# Operação segura do projeto

## O que conta como candidatura

`applied` novo só é gravado quando o portal mostra uma confirmação após o envio e
o agente guarda um recibo. Uma vaga que já aparece como aplicada vira
`already_applied` e não aumenta a meta da rodada. Envios antigos sem recibo
recebem `legacy_unverified`; não entram na contagem de envios novos. Para
auditar um registro histórico, use `linkedin-apply reconcile-receipt JOB_ID
--receipt "referência" --sent-at YYYY-MM-DD` (a data é opcional). Um envio manual
novo exige `linkedin-apply review --applied JOB_ID --receipt "referência"`.

Confirmações genéricas de páginas externas e cliques de envio sem recibo ficam
pendentes. Não reenvie uma vaga pendente antes de verificar o portal ou o e-mail.

## Currículos por vaga

O agendamento procura e pontua vagas. Quando a exigência de versão LaTeX está
ativa, prepara rascunhos para vagas aprovadas e só tenta enviar as que já têm
versão publicada. A preparação é uma cópia de trabalho da base; ainda exige
adaptação factual e revisão do PDF, conforme `docs/CURRICULOS_POR_VAGA.md`.
Sem versão publicada, a vaga não é declarada como enviada.

`linkedin-apply resume-repo pending` lista as vagas que aguardam currículo.
Depois de editar o rascunho, publique com `resume-repo publish JOB_ID`.
O PDF fica vinculado por hash; a publicação, feita após a revisão, aprova essa
versão para envio. A candidatura usa exatamente esse arquivo. O agendamento
exige também a pontuação mínima configurada.

## Interface local e dados

Inicie com `linkedin-apply ui` e abra o **link privado** impresso no terminal.
Todas as rotas da API exigem essa sessão. A interface aceita apenas endereços
locais e bloqueia chamadas de outras origens. Não compartilhe o link, a pasta
`data/` nem `browser_profile/`. A configuração de um provedor de IA externo
pode enviar trechos de currículo, fatos profissionais, anúncios e perguntas de
formulário a esse provedor; veja `SECURITY.md`.

Para backup, use `linkedin-apply profile-backup export caminho.cbackup` e informe
uma senha forte quando solicitado. O arquivo é criptografado e inclui perfil,
versões LaTeX e banco SQLite consistente; não inclui cookies, senhas nem
configuração `.env`. Restaure somente em uma pasta vazia com
`linkedin-apply profile-backup import caminho.cbackup copia-limpa-do-projeto`.
A importação também aceita uma pasta vazia, mas nunca substitui arquivos de
outro candidato.
Para iniciar o perfil de outra pessoa, use
`linkedin-apply profile-backup scaffold pasta-da-outra-pessoa` e preencha o
modelo em branco. Não importe o backup de um candidato no projeto de outro.

O arquivo privado `profile/consent.yaml` registra a preferência permanente para
aceitar termos **obrigatórios e usuais de recrutamento**. O agente não usa essa
preferência para marketing, ofertas de parceiros, banco de talentos, futuras
vagas ou declarações de competência. Cada aceite automático guarda texto,
URL, vaga e horário em `data/consent_events.jsonl`. Uma cláusula nova ou mista
continua pendente até ser revisada; o aceite específico pode ser registrado
em `intake.yaml` sob `agreements` com a frase exata como chave.

## Limites de validação

As verificações automáticas provam integridade, extração de texto, duas páginas,
contato e tamanho mínimo do currículo. Não existe nota universal “10/10” para
ATS ou leitura humana. Antes de enviar, ainda é necessário conferir a aderência
à vaga, a veracidade das competências, a aparência do PDF e o recibo do portal.
Os testes locais não substituem teste real em cada ATS.
