# RenPySlim

> Ferramenta completa para reduzir o tamanho e empacotar recursos de jogos Ren'Py · Ren'Py asset slimming & packaging toolkit

**🌐 Idioma:** [简体中文](../README.md) | [English](README.en.md) | [Русский](README.ru.md) | [Español](README.es.md) | **Português (BR)** | [Türkçe](README.tr.md) | [Deutsch](README.de.md) | [Français](README.fr.md)

**Licença: [AGPL-3.0](../LICENSE)** · Avisos de terceiros em [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

> Este projeto usa IA de forma intensiva; recomendamos que você verifique o código antes de usar. O desenvolvedor não se responsabiliza por quaisquer consequências causadas pelo uso incorreto. **Seus dados valem ouro!**

---

## O que é isso

O RenPySlim ajuda desenvolvedores de jogos Ren'Py a deixar suas obras **menores, mais organizadas e prontas para publicar**, tudo em um só fluxo:

- **Análise** — varre o projeto em busca de recursos grandes demais e gera um relatório com tamanho, problemas e recomendações
- **Compressão** — redução completa de imagens, áudio, vídeo e fontes, reescrevendo automaticamente as referências nos scripts;
  o padrão prioriza a qualidade (q95, quase sem perdas), e a otimização em paralelo aproveita todos os núcleos do processador
- **Empacotamento** — usa o SDK oficial para gerar pacotes de lançamento para PC / Mac / Android
- **Apenas otimizar, sem empacotar** — quando você só quer reduzir o tamanho por enquanto e não gerar instalador, pule o empacotamento pelo SDK; dá para empacotar depois, quando quiser
- **Redução de obra pronta** — reduz com segurança um jogo já empacotado (pasta ou zip/7z/rar), entra e sai direto
- **Redução de APK** — o pacote Android também pode ser reduzido: imagens viram WebP, áudio vira OGG (remapeamento em tempo de execução, sem alterar as referências), com reassinatura automática
- **Pré-análise de APK** — escolha o pacote e receba um check-up somente leitura: quantos recursos podem ser otimizados, duas estimativas de economia (nível padrão e redução máxima),
  situação da assinatura e reconhecimento da estrutura Ren'Py; veja o relatório antes de decidir como executar, sem alterar um único byte do pacote original
- **Desbloqueio por descompilação** (experimental) — para obras sem código-fonte, o unrpyc embutido recupera os scripts;
  imagens/áudio dentro dos pacotes também podem ser convertidos de formato e, depois, empacotados de volta nos pacotes RPA exatamente como antes

Junto vem um "check-up" completo do projeto em quatro itens: detecção de recursos sem uso,
limpeza de lixo antes de empacotar, detecção de arquivos duplicados e relatório de
caracteres faltando na fonte — e, após cada otimização, o lint oficial é executado automaticamente para validar.

**Seguro por padrão**: todas as operações primeiro copiam para uma cópia de trabalho, os originais ficam intactos; "se não ficou menor, não substitui";
recursos sem referência encontrada jamais são renomeados; cada execução gera um relatório de análise e uma lista de alterações.

## Início rápido

**Usuários comuns**: baixe o `RenPySlim.exe` na página de
[Releases](https://github.com/AxelBeary/renpyslim/releases), dê um clique duplo para executar e o navegador abre a interface automaticamente.

**Desenvolvedores**:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
python main.py            # iniciar a interface gráfica
```

## Interface gráfica (recomendado)

A interface tem layout com barra lateral, suporta **中文 / English / Русский / Español / Português (BR) / Türkçe / Deutsch / Français** e
**tema claro/escuro** (alterne no canto superior direito; se você não escolher manualmente,
ela segue o idioma do navegador e a aparência do sistema, e a sua escolha fica memorizada).
Quatro portas de entrada: **Super Empacotador / Redução de Obra Pronta / Redução de APK / Redução de Fonte**.

### Guia principal em quatro passos

1. Preencha o caminho (ou clique em "Navegar por arquivo compactado/Navegar por pasta" para abrir a caixa de seleção) e clique em "Escanear e analisar" → veja o relatório de análise
2. Marque as otimizações desejadas e escolha o nível de compressão
3. Clique em "Iniciar execução" → acompanhe a barra de progresso e os logs em tempo real
4. Ao final, receba o resultado otimizado / os pacotes oficiais de lançamento

Na página de APK também é possível clicar em "Escanear e analisar" primeiro: a tabela de entradas somente
leitura mostra os recursos otimizáveis e as duas estimativas de economia; só depois de confirmar você inicia
a execução. A análise em si não descompacta nem altera o pacote original.

### Operações práticas

- **Arraste um zip / 7z / rar / APK / pasta direto para o ícone da ferramenta**: o caminho é preenchido automaticamente e abre a função correspondente
- Se a ferramenta já estiver aberta e você arrastar um novo arquivo, ela abre uma nova aba para processá-lo, sem iniciar outra instância
- Os caminhos usados ficam guardados em "Usados recentemente", prontos com um clique

### As quatro portas de entrada

- **Super Empacotador**: aponte para a pasta do projeto; após a otimização, o SDK oficial é chamado para empacotar (PC/Mac/Android);
  é possível marcar "Empacotar recursos dentro de um pacote RPA" (canal oficial); também é possível marcar "Apenas otimizar, sem empacotar"
  para apenas reduzir o tamanho, sem gerar instalador (não precisa do SDK) — quando quiser empacotar, basta desmarcar e executar de novo
- **Redução de Obra Pronta**: aponte para a pasta da obra pronta ou simplesmente entregue um arquivo zip / 7z / rar (descompactação automática,
  redução e reempacotamento automático para entrega, com suporte a arquivos protegidos por senha); pacotes RPA encontrados são abertos, otimizados e reconstruídos automaticamente;
  se dentro do arquivo compactado houver um APK, ele é transferido automaticamente para a redução segura de APK; a opção experimental
  "Descompilar scripts para desbloquear conversão de formato", nas opções avançadas, permite que até obras sem código-fonte aproveitem a conversão de formato
- **Redução de APK**: escolha um arquivo .apk e resolva em três passos (nível / interruptor de redução máxima / assinatura entre três opções,
  com geração automática de uma nova chave por padrão), gerando um pacote reduzido pronto para instalar; antes de iniciar, você pode
  clicar em "Escanear e analisar" para ver o relatório
- **Redução de Fonte** (ferramenta independente): não precisa de um projeto de jogo — basta escolher a fonte + a origem do texto para reduzir;
  coleções ttc/otc são separadas automaticamente e geradas por peso de fonte; nunca sobrescreve o original e inclui a lista de caracteres usados

### Imagens e vídeos

Em jogos já compilados, `--max-image-dim 1920` limita o lado maior das imagens compatíveis a 1920 pixels, inclusive em arquivos RPA. Use 0 para desativar o redimensionamento. Alguns arquivos podem ficar maiores. `--videos` usa o FFmpeg e aceita `.mkv`. Essas duas opções não se aplicam a APKs. Guarde o original e teste a inicialização do jogo após usar `--remap`. A conversão substitui as imagens na cópia gerada. Jogos que leem os dados das imagens diretamente podem não iniciar.

### Redução de fontes com consciência de idiomas

A redução de fontes organiza o texto do jogo por idioma de tradução (pasta tl/) e trabalha sempre no modo
«pacote multilíngue»: as fontes deixam de carregar os glifos de todos os idiomas indiscriminadamente. São
reduzidas em três níveis: fontes de tags inline mantêm exatamente os caracteres que exibem; fontes referenciadas
por apenas alguns idiomas (p. ex., uma fonte só do tailandês) ficam restritas aos idiomas que realmente servem;
quando a atribuição não é certa, o conjunto completo de caracteres é mantido automaticamente — nunca aparecem
quadrados de caractere ausente. Os avisos de caracteres faltantes são conferidos contra o conjunto realmente
efetivo de cada fonte, para que jogos que misturam fontes por idioma não sejam mais afogados em falsos alarmes.

Fontes de ícones não são mais reduzidas por engano: ao ler strings `.rpy`, escapes como `\uf93f` são
restaurados, e os pontos de código exclusivos de ícones entram no conjunto de caracteres. Fontes de
ícones/símbolos (com tabela de glifos dominada por pontos de código de ícones, ou referenciadas
principalmente pela propriedade `font` de um displayable) são preservadas por inteiro e não passam por
subconjunto por padrão. Para pular explicitamente a redução de fontes, use `--no-font-subset` ou inclua
a fonte em `exclude` no `renpyslim.toml` (por exemplo, `exclude = ["fonts/tabler-icons.ttf"]`). O
`font_glyph_audit` no resultado registra glifos totais, de ícones e de uso privado antes e depois;
remover pontos de código de ícones ou reduzir drasticamente os glifos mantidos gera um aviso, e fontes
de ícones não recebem mais alertas enganosos de “faltam letras/sinais comuns”.

### Garantias durante a execução

- Durante a execução você pode clicar em "Parar tarefa" a qualquer momento (o que já foi concluído é mantido); se a tarefa falhar, um despejo de erro é salvo automaticamente
- **Histórico de tarefas**: tarefas da interface e da CLI são gravadas em disco (no máximo 50, e a página de configurações lista 20 por padrão);
  depois de reiniciar a ferramenta ainda dá para consultar o que foi feito, se deu certo e onde estão os artefatos; comandos de consulta como `env` / `history`
  não são registrados. Apenas o resumo é guardado, nunca o log completo — e o resumo pode conter caminhos desta máquina,
  então confira antes de compartilhar capturas de tela ou arquivos
- **Ações no resultado e exportação**: na área de resultados dá para abrir a pasta de saída, localizar o arquivo no Explorador de Arquivos e copiar o caminho;
  o relatório de análise pode ser exportado em JSON / CSV (a exportação usa os dados completos, sem o limite de 300 linhas da tabela;
  acima disso a tabela avisa claramente que os dados foram "truncados")
- **Confirmação de operações perigosas**: ao marcar "Modificar os arquivos originais diretamente", uma caixa de confirmação aparece antes de enviar (com o foco em cancelar por padrão)
- **Acessibilidade**: navegação com botões nativos, rótulos e avisos de estado aria, foco de teclado visível,
  respeito à configuração do sistema de "reduzir animações"; no tema claro, o contraste do texto foi escurecido conforme critérios de legibilidade
- Quando houver versão nova, a interface avisa (comparando com o GitHub Releases)
- Se faltarem FFmpeg / 7-Zip, a interface mostra o método exato de instalação (comando winget ou endereço para download)
- Para sair: clique com o botão direito no ícone da bandeja (canto inferior direito) → Sair da ferramenta, ou use o botão "Sair da ferramenta" no canto inferior esquerdo da barra lateral
  (fechar a página do navegador não encerra a ferramenta)

## Modo headless (para scripts/automação, saída em JSON o tempo todo)

```
python cli.py env                                  # checagem do ambiente
python cli.py analyze <caminho ou .apk>            # análise (.apk entra na pré-análise somente leitura)
python cli.py optimize <caminho> --preset balanced # otimização (modo projeto = só otimizar, sem empacotar)
python cli.py full <projeto> --platforms pc,mac    # otimização + empacotamento
python cli.py slimfont <fonte> <textos...>         # redução de fonte independente
python cli.py slimapk <apk> --remap --gen-key      # redução de APK (imagens WebP / áudio OGG + reassinatura)
python cli.py history --limit 20                   # ver o histórico de tarefas (--clear limpa)
```

> Assistentes de IA / scripts de automação: leia primeiro o [AGENTS.md](../AGENTS.md) (inclui regras de segurança e solução de erros).

## Requisitos do ambiente

| Dependência | Para que serve | Observações |
|---|---|---|
| Python 3.11+ | Versão do interpretador necessária para executar a ferramenta a partir do código-fonte | Só vale para quem executa a partir do código-fonte; o exe publicado já traz o próprio interpretador embutido, então os usuários comuns não precisam de nada (o mínimo é definido pelo limite inferior das dependências, veja requirements.txt) |
| Ren'Py SDK | Empacotamento, compilação dos scripts de remapeamento de APK | Geralmente é encontrado automaticamente; se não for, indique-o em "Configurações" na interface |
| FFmpeg | Otimização de áudio/vídeo | Pode estar no PATH ou na pasta bin ao lado do programa |
| Java/JDK | Empacotamento Android, reassinatura de APK | Na primeira vez, o empacotamento Android exige concluir antes a configuração do Android no lançador do Ren'Py |

O serviço da interface escuta por padrão em 127.0.0.1:52786 (porta pouco comum); se estiver ocupada,
usa automaticamente uma porta livre atribuída pelo sistema. Use a variável de ambiente `RENPYTOOLS_PORT` para especificar outra porta.

## Mecanismos de segurança

| Mecanismo | Descrição |
|---|---|
| Cópia de trabalho | Por padrão copia para uma cópia antes de mexer; nem um byte do original é alterado |
| Pré-checagem de disco | Antes de copiar a cópia de trabalho, gravar o backup forçado e descompactar/regravar o APK, o espaço necessário é calculado (com 10% de folga); se faltar, o erro já vem em linguagem clara |
| Validação de plataformas | Antes de empacotar, a lista de plataformas é validada como não vazia e válida; se falhar, o SDK nem é procurado, o diretório de trabalho não é criado e a otimização não roda |
| Pré-análise somente leitura | A pré-análise de APK lê apenas a tabela de entradas do ZIP: não descompacta, não cria diretório de trabalho e não altera o pacote original |
| Backup obrigatório | Ao marcar "Modificar os arquivos originais diretamente", primeiro é gerado um arquivo de backup completo (incluindo os saves) |
| Sem redução, sem substituição | Cada otimizador grava primeiro em arquivo temporário e só substitui quando o tamanho realmente diminui |
| Bloqueio por referência | Recursos sem referência literal nos scripts são comprimidos no lugar, nunca renomeados |
| Proteção das pastas do motor | Nos modos obra pronta/APK, renpy/, lib/ e assets/x-renpy/ nunca são tocados |
| Só marcar, nunca excluir | Arquivos suspeitos de não serem referenciados, por padrão, apenas entram no relatório; mesmo com a opção ativada, são movidos para a quarentena |
| Limpeza de lixo só exclui itens regeneráveis | Cache/logs/bytecode; no modo de modificar os originais diretamente, são ignorados automaticamente para proteger os saves |
| Imagens nunca são condenadas | O Ren'Py carrega imagens automaticamente pelo nome do arquivo; não achar a referência não significa que não é usada |
| Proteção contra entrada maliciosa | Desserialização com lista branca dos índices de pacotes; higienização dos caminhos das entradas de arquivos compactados (defesa contra zip-slip) |
| Abertura/localização segura | Todos os caminhos são normalizados antes do uso (recolhendo `..`, só caminhos absolutos desta máquina, recusa UNC/compartilhamentos de rede); abrir a pasta ou selecionar o arquivo usa a API do Shell do sistema (sem montar linha de comando) e nunca executa arquivos |
| Privacidade do histórico | O histórico de tarefas guarda apenas o resumo e os caminhos dos artefatos, não o log completo, e pode ser limpo com um clique |
| Somente local | O serviço escuta apenas em 127.0.0.1 e verifica a origem das requisições; inacessível pela internet |
| Token de escrita | Um token de sessão é gerado na inicialização (URL → sessionStorage → `X-RenPySlim-Token`) e exigido apenas para escritas; outros processos na mesma máquina não conseguem se passar pela página |
| Lint automático após a otimização | A verificação estática oficial faz parte do fluxo, com saída arquivada em validation.txt |
| Lista de alterações | Cada execução gera o changelog.json, registrando todas as modificações |

## Fronteiras de segurança

- O serviço **escuta apenas em 127.0.0.1** (endereço "somente desta máquina"): outros dispositivos
  da rede local ou da internet simplesmente não conseguem estabelecer conexão; não é preciso configurar firewall,
  e não recomendamos expô-lo na internet de forma alguma;
- A ferramenta não oferece, nem pretende oferecer, uma opção de "abrir acesso pela rede"; se você modificar o código-fonte por conta própria,
  **desaconselhamos fortemente** alterar o endereço de escuta para 0.0.0.0 ou um endereço público — a interface não tem login/autenticação,
  e expô-la equivale a entregar a capacidade de ler e gravar arquivos desta máquina para qualquer pessoa que consiga acessá-la;
- A própria ferramenta não acessa a internet por iniciativa própria; a única exceção é "verificar novas versões" (comparando com o GitHub Releases;
  em caso de falha, é ignorada silenciosamente, sem afetar nenhuma funcionalidade).

## Testes

```
.venv\Scripts\python -m pytest tests -q
```

Cobre leitura/escrita de pacotes RPA (incluindo os dois formatos, antigo e novo, e bloqueio de pacotes maliciosos), segurança da reescrita de referências,
otimização de fontes/imagens sem corromper os arquivos originais, análise de rpyc, redução de APK (proteção do motor / remoção de assinatura /
conversão de caminhos com prefixo x- / geração de chaves), pré-análise somente leitura de APK, histórico de tarefas (batimento cardíaco / detecção de
processo vivo / poda / tolerância a registros corrompidos), validação prévia das plataformas de empacotamento, pré-checagem de espaço em disco,
logs estruturados code/params, cancelamento e despejos de erro, padrões seguros, regressões de correções de auditoria, proteção local do backend e
ações de segurança, sintaxe do trio de front-end (executa `node --check` quando o Node está instalado e pula quando não está),
integridade dos dicionários de interface nos oito idiomas, além da consistência entre a lista de dependências e a lista congelada (requirements.txt e lock: os limites mínimos não se descolam, o lock fixa versões exatas e não se pode regredir para versões com CVE conhecidas). O número de
testes não é fixado aqui de propósito — o que vale é o resultado da coleta de
`python -m pytest tests -q`.

## Desenvolvimento

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -r requirements-dev.txt pyinstaller
python main.py            # iniciar a interface gráfica
build_exe.bat             # reempacotar o exe
```

**Mantenedores/Agentes, leiam primeiro:**

- [docs/ARCHITECTURE.md](ARCHITECTURE.md): planta da arquitetura, linhas vermelhas de segurança, guia de extensão
- [docs/BACKLOG.md](BACKLOG.md): arquivo de requisitos e pendências (novas ideias entram aqui primeiro)
- [docs/STATUS.md](STATUS.md): estado da passagem de bastão e resultados de testes reais

## Suporte a vários idiomas / Localization

| Idioma | Interface | Documentação | Situação |
|---|---|---|---|
| 简体中文 | ✅ padrão | ✅ documento original (zh) | Disponível |
| English | ✅ | [README.en.md](README.en.md) | Disponível |
| Русский | ✅ | [README.ru.md](README.ru.md) | Disponível |
| Español | ✅ | [README.es.md](README.es.md) | Disponível |
| Português (BR) | ✅ | ✅ este documento | Disponível |
| Türkçe | ✅ | [README.tr.md](README.tr.md) | Disponível |
| Deutsch | ✅ | [README.de.md](README.de.md) | Disponível |
| Français | ✅ | [README.fr.md](README.fr.md) | Disponível |

Quer adicionar um novo idioma? Veja o "Guia de tradução" no [CONTRIBUTING.md](CONTRIBUTING.md) —
basta adicionar um dicionário à interface e um arquivo README.<código do idioma>.md à documentação.

## Licença e conformidade

- Este projeto é publicado sob a **AGPL-3.0**: você pode usar, modificar e distribuir este software livremente,
  mas versões modificadas (inclusive ao oferecer o serviço pela rede) devem ser abertas com a mesma licença.
  Reduzir o seu próprio jogo para uso pessoal não tem qualquer restrição; a obrigação de código aberto só se aplica ao distribuir versões modificadas.
- Declarações completas das dependências de terceiros e das implementações de referência de formatos:
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
  (inclui conformidade LGPL do pystray, agradecimentos ao formato Ren'Py e limites dos programas externos)
- Para contribuir, leia primeiro o [CONTRIBUTING.md](CONTRIBUTING.md);
  vulnerabilidades devem seguir o canal privado de relatório em [SECURITY.md](SECURITY.md).
- Ren'Py é marca registrada/projeto de Tom Rothamel e colaboradores; este projeto não tem afiliação com ele —
  é uma ferramenta independente de terceiros criada para a comunidade Ren'Py.
