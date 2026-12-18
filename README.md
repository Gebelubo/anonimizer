# Motor de anonimização de textos

## Visão geral

O motor de anonimização identifica informações pessoais, sensíveis e potencialmente identificáveis em textos em português e substitui os trechos encontrados por marcadores genéricos ou pseudônimos. A implementação utiliza uma abordagem híbrida, combinando regras, reconhecimento de padrões, análise contextual, dicionários e modelos de processamento de linguagem natural (PLN).

O objetivo é reduzir a exposição de informações identificáveis sem comprometer desnecessariamente a estrutura e o contexto do texto original. O processamento padrão ocorre localmente, sem depender de uma API externa de reconhecimento de entidades.

## Como funciona

O processamento é dividido em cinco etapas:

1. **Inicialização:** carregamento do modelo de linguagem spaCy, dos reconhecedores do Microsoft Presidio, dos recursos linguísticos e das configurações.
2. **Detecção:** execução de diferentes detectores sobre o texto original. Cada detector identifica possíveis entidades, incluindo seu tipo, posição inicial, posição final e pontuação de confiança.
3. **Consolidação:** combinação dos resultados dos detectores, tratamento das zonas correspondentes aos rótulos de campos e filtragem das categorias desabilitadas pelo usuário.
4. **Substituição:** geração dos marcadores ou pseudônimos e substituição das entidades detectadas por meio do Presidio Anonymizer.
5. **Retorno:** disponibilização do texto processado, das posições das entidades antes e depois da substituição, da quantidade de ocorrências por tipo e, quando aplicável, do mapeamento de pseudônimos.

```mermaid
flowchart TD
    A[Texto original] --> B[Motor de detecção]
    B --> C1[Padrões e documentos]
    B --> C2[Campos e credenciais]
    B --> C3[Contexto e dicionários]
    B --> C4[spaCy e truecase]
    B --> C5[Modelos opcionais]
    C1 --> D[Consolidação das entidades]
    C2 --> D
    C3 --> D
    C4 --> D
    C5 --> D
    D --> E[Filtragem por categoria]
    E --> F{Modo selecionado}
    F -->|total| G[Marcadores genéricos]
    F -->|pseudo| H[Pseudônimos numerados]
    G --> I[Presidio Anonymizer]
    H --> I
    I --> J[Texto processado e metadados]
```

## Detectores

A estratégia de detecção combina múltiplas fontes para ampliar a cobertura de informações que não seriam necessariamente identificadas por um único modelo ou conjunto de regras.

| Detector | Funcionamento |
| --- | --- |
| `patterns` | Detecta entidades com formatos conhecidos utilizando reconhecedores do Presidio e regras de padrões, como e-mails, cartões, IPs, URLs e datas, além dos documentos brasileiros (`br_documents.py`). |
| `fields` | Identifica informações associadas a campos estruturados ou rótulos presentes no texto. |
| `secrets` | Busca informações relacionadas a credenciais e outros segredos. |
| `context` | Utiliza indícios contextuais para reconhecer informações cuja identificação depende das palavras ao redor, como "meu nome é …", "Sr. …", "moro em …", "Rua … 123". |
| `gazetteer` | Utiliza listas de palavras e recursos linguísticos para auxiliar na identificação de entidades. |
| `spacy` | Emprega reconhecimento de entidades nomeadas (NER) para identificar entidades em linguagem natural. |
| `spacy_truecase` | Complementa o reconhecimento de entidades do spaCy considerando a capitalização do texto. |
| `transformers` | Detector opcional baseado em modelos da arquitetura Transformer. |
| `gliner` | Detector opcional baseado em GLiNER para reconhecimento de entidades. |
| `slm` | Detector opcional baseado em um modelo de linguagem acessado pelo endpoint configurado. |

Os sete primeiros detectores compõem a configuração padrão. Os três últimos são opcionais e ficam desabilitados por padrão.

Todos os detectores recebem o texto original. Seus resultados são encaminhados à função de consolidação `D.combine()`, juntamente com as zonas de rótulos identificadas por `S.label_zones()`. A consolidação ocorre antes da aplicação das preferências de ocultação e da etapa de substituição.

### Regras de formato e de contexto

Além dos validadores de dígito verificador, o motor reconhece formatos que aparecem em documentos reais mesmo quando o número não é válido. Um número digitado errado continua sendo um dado pessoal.

| Tipo | Regra |
| --- | --- |
| PIS | Formato oficial `123.45678.90-1` com dígito verificador válido, ou com a palavra PIS/NIS/NIT por perto. O agrupamento alternativo `123.4567.890-1` também é aceito. |
| Cartão | Números agrupados como impressos no cartão: 4-4-4-4 (Visa, Master, Elo) ou 4-6-5 (Amex). O algoritmo de Luhn e palavras como "cartão" e "crédito" só aumentam a confiança. |
| Telefone | Números no plano atual de numeração e também `(DD) NNNN-NNNN` / `(DD) NNNNN-NNNN` com qualquer primeiro dígito, como celulares antigos de 8 dígitos. |
| Endereço | `Rua/Avenida/Travessa/Via … , 123`, incluindo `casa 12`, `s/n` e `sem número`. O bairro escrito logo depois do número também é ocultado ("Rua X, 120, Centro"). |
| Estado | Siglas isoladas depois de preposição, vírgula, barra ou da palavra "estado": "de SP", "em GO", "Campinas/SP", "estado AM". |
| Pessoa | Palavra com inicial maiúscula depois de um título ou cumprimento é tratada como nome, mesmo que também seja nome de cidade ou não esteja nas listas: "Sr. Vitória", "Oi Jalise Balcervi", "E aí, Nathallia". Um nome desconhecido logo antes de um sobrenome conhecido ("Chimenes Oliveira") e as partículas do sobrenome ("dos Santos Silva") entram no mesmo trecho. |

### O que não é ocultado

Para não apagar contexto sem necessidade, a consolidação descarta trechos que parecem nomes, mas não são dados sobre uma pessoa:

- saudações, interjeições e verbos que abrem frases, que o spaCy costuma marcar como pessoa ou organização: "Oi", "Olá", "Bora", "Declaro", "Prezado";
- uma única palavra comum no início da frase ("Para", "Oi"), a menos que um detector estruturado (`patterns`, `fields` ou `context`) a confirme;
- feriados e palavras genéricas: "Páscoa", "Carnaval", "Recursos Humanos";
- entidades públicas conhecidas: nomes de documentos (a palavra "CPF", não o número), órgãos públicos (SUS, INSS, Receita Federal), partidos políticos e grandes clubes de futebol.

Nomes de clubes ou partidos que também são nomes de pessoa, de lugar ou palavras comuns (Vitória, Bahia, Santa Cruz, e o partido Novo, além de "PR", que também é a sigla do Paraná) ficam fora dessa lista, para não deixar vazar uma pessoa ou um lugar.

As listas ficam em `NEVER_ENTITY` e `PUBLIC_ENTITIES`, em `detection.py`.

### Processamento de linguagem natural

O motor utiliza o primeiro modelo spaCy instalado, seguindo esta ordem de preferência:

1. `pt_core_news_lg`
2. `pt_core_news_md`
3. `pt_core_news_sm`

Caso nenhum deles esteja instalado, a inicialização gera a exceção `ModelNotFound`.

Para otimizar o processamento, o motor desativa o parser sintático do modelo quando disponível e utiliza um pipeline simplificado de tokenização na análise dos padrões do Presidio. O modelo completo é utilizado pelos detectores estatísticos de entidades.

## Informações identificadas

O motor define rótulos em português para os seguintes tipos de informação:

| Grupo | Exemplos de entidades |
| --- | --- |
| Identificação pessoal e institucional | Pessoas, organizações, locais e endereços. |
| Documentos brasileiros e internacionais | CPF, CNPJ, RG, CNH, PIS, CNS, título de eleitor, RENAVAM e passaporte. |
| Contatos e endereços digitais | E-mail, telefone, CEP, endereços IP e URLs. |
| Informações bancárias | Conta bancária, chave Pix, cartão e IBAN. |
| Registros e identificadores | Processos, placas de veículos, chassis, códigos internos e registros profissionais. |
| Credenciais | Segredos, nomes de usuário e endereços MAC. |
| Outras informações | Datas, coordenadas geográficas, valores monetários, dados sensíveis e dados pessoais. |

A presença de um tipo nessa lista indica que o motor possui um rótulo de substituição correspondente; a efetiva identificação depende dos detectores habilitados e de suas capacidades.

## Modos de anonimização

O motor oferece dois modos de substituição.

### 1. Anonimização total (`total`)

Modo padrão. Cada entidade encontrada é substituída por um marcador genérico, entre colchetes, que representa seu tipo.

Por exemplo, considerando que todas as entidades do exemplo sejam detectadas:

**Entrada:**

```text
Maria Souza enviou um e-mail para maria@example.com. Maria Souza mora em Recife.
```

**Saída ilustrativa:**

```text
[PESSOA] enviou um e-mail para [EMAIL]. [PESSOA] mora em [LOCAL].
```

O texto preserva sua estrutura geral, mas não permite distinguir, pelos marcadores, dois indivíduos diferentes identificados como pessoas.

Nesse modo, o resultado não inclui uma tabela de correspondência entre os marcadores e os valores originais.

### 2. Pseudonimização (`pseudo`)

Cada entidade é substituída por um identificador numerado, permitindo manter referências consistentes dentro do texto.

**Entrada:**

```text
Maria Souza conversou com João Lima. Maria Souza enviou um e-mail para maria@example.com.
```

**Saída ilustrativa:**

```text
PESSOA_1 conversou com PESSOA_2. PESSOA_1 enviou um e-mail para EMAIL_1.
```

O motor mantém um registro de pseudônimos associando cada identificador ao respectivo valor original:

| Pseudônimo | Valor original |
| --- | --- |
| PESSOA_1 | Maria Souza |
| PESSOA_2 | João Lima |
| EMAIL_1 | maria@example.com |

Os pseudônimos são atribuídos por tipo de entidade, em ordem de leitura. O motor normaliza os valores e seus espaços para verificar se uma entidade já recebeu um pseudônimo.

Para nomes de pessoas, também utiliza uma heurística baseada nos conjuntos de palavras dos nomes, desconsiderando conectores. Dessa forma, um nome completo e uma referência parcial, como "Maria Souza" e "Maria", podem receber o mesmo pseudônimo. Essa associação é heurística e pode unir pessoas diferentes que compartilham nomes.

A consistência entre diferentes chamadas, como páginas de um PDF, é obtida reutilizando a mesma instância da classe `Pseudonyms`. Nesse caso, cada chamada retorna apenas os novos mapeamentos criados; o registro compartilhado conserva os anteriores.

> A pseudonimização não elimina definitivamente a ligação com os dados originais. O mapeamento deve ser tratado como informação confidencial e protegido contra acesso indevido. Ele guarda o primeiro valor associado a cada pseudônimo, não todas as suas variações textuais.

## Configuração

As preferências são armazenadas em um arquivo `config.json`, localizado no mesmo diretório do módulo principal do motor. Caso o arquivo não possa ser lido, são utilizadas as configurações padrão.

Exemplo:

```json
{
  "use_transformers": false,
  "use_gliner": false,
  "slm": {
    "enabled": false
  },
  "hide": {
    "credentials": true,
    "codes": true,
    "sensitive": true,
    "financial": true,
    "location": true,
    "other": true
  }
}
```

### Categorias configuráveis

| Chave | Informações controladas |
| --- | --- |
| `credentials` | Segredos, nomes de usuário e endereços MAC. |
| `codes` | Códigos internos, registros profissionais e chassis. |
| `sensitive` | Entidades classificadas como dados sensíveis. |
| `financial` | Valores monetários. |
| `location` | Coordenadas geográficas. |
| `other` | Entidades genéricas classificadas como dados pessoais. |

O valor `true` mantém a ocultação da categoria; `false` faz com que suas entidades detectadas permaneçam no texto. Entidades não vinculadas a essas categorias não são desabilitadas por essa configuração. Por exemplo, desabilitar `financial` não desabilita a ocultação de contas bancárias, e desabilitar `location` não desabilita nomes de locais.

Também é possível configurar a lista `sources` de detectores principais. Os detectores de campos e segredos são reincluídos automaticamente quando ausentes dessa lista.

Os modelos opcionais podem ser configurados por meio de `transformers_model`, `gliner_model` e da seção `slm`, que aceita `enabled`, `url`, `model`, `timeout` e `num_ctx`. Falhas na inicialização dos detectores opcionais são registradas em `optional_errors`.

## Estrutura do resultado

O método `Anonymizer.process()` retorna uma instância de `AnonResult`:

| Campo | Descrição |
| --- | --- |
| `text` | Texto após a substituição das entidades. |
| `input_spans` | Posições das entidades no texto original e seus rótulos. |
| `output_spans` | Posições das substituições no texto processado e seus rótulos. |
| `mapping` | Mapeamento de pseudônimos para valores originais, disponível no modo `pseudo`. |
| `counts` | Número de ocorrências detectadas por rótulo. |

As posições são representadas por objetos `Span`, com os campos `start`, `end` e `entity`.

O método `DetectionEngine.detect_each()` também permite obter separadamente os resultados de cada detector e seu tempo de execução, auxiliando na inspeção e avaliação do motor.

## Privacidade e processamento local

A configuração padrão utiliza detectores locais. Os reconhecedores de e-mail e URL utilizam a lista de sufixos de domínio incluída no pacote `tldextract`, evitando que essa biblioteca precise baixá-la durante a execução.

Caso o detector SLM seja ativado, o processamento dependerá do endpoint configurado. Para manter o processamento local, deve-se utilizar um endpoint local e garantir que o serviço não encaminhe o conteúdo para terceiros. Modelos opcionais também podem exigir a instalação ou obtenção prévia de seus recursos.

## Avaliação

O script `test/run_benchmarks.py` mede o motor sobre bases de dados de PII anotadas. Para cada linha, o texto original é anonimizado e o texto devolvido é alinhado com o original, para descobrir onde cada placeholder `[…]` caiu. Esses trechos são comparados com os índices `start`/`end` do gabarito.

```bash
python test/run_benchmarks.py                            # base padrão, 5000 linhas
python test/run_benchmarks.py --limit 500 --only-failures
python test/run_benchmarks.py --offset 2500              # pula as primeiras 2500 linhas
python test/run_benchmarks.py --all-categories           # conta também o que o motor não cobre
python test/run_benchmarks.py --threshold 1.0            # cada entidade precisa sumir por inteiro
python test/run_benchmarks.py --system dataset-pred      # linha de base: predições GLiNER gravadas na base
```

**Métrica principal:** `rows_correct_rate`, a fração de linhas em que todas as entidades do gabarito ficaram sob um placeholder. Por padrão, isso exige pelo menos 80% dos caracteres de cada entidade, sem contar espaços. O tipo do placeholder não conta: `[PESSOA]` no lugar de `first_name` está correto.

**Métricas secundárias:**

- `rows_exact_rate`: os placeholders caíram exatamente nos trechos do gabarito;
- `entity_recall`: fração das entidades ocultadas;
- `placeholder_precision`: fração dos placeholders que cobrem uma entidade do gabarito;
- acerto por categoria e por rótulo.

**Escopo:** só conta o que o anonimizador se propõe a fazer. Cada base traduz seus rótulos para os tipos do motor (`label_map`), e o motor declara os tipos que cobre, lidos de `engine.py` e do `config.json`. Entidades fora desse conjunto são ignoradas. É o caso das descrições em texto livre de religião, saúde ou opinião política (`personal_description_of_*`): o motor só as procura com o detector SLM ligado.

**Resultado:** o JSON é salvo em `test/results/` e traz, para cada linha:

- `text`: o texto original;
- `expected`: o texto com o gabarito trocado por placeholders;
- `obtained`: o texto devolvido pelo motor;
- `leaked`: as entidades que vazaram;
- `extra_placeholders`: os placeholders que não correspondem a nenhuma entidade do gabarito.

Para adicionar outra base, crie uma subclasse de `BenchmarkDataset` e registre-a em `DATASETS`. Para avaliar outro anonimizador, crie uma subclasse de `AnonymizerSystem` e registre-a em `SYSTEMS`.

### Resultados

Base `arthrod/gliner-opf-ptbr-pii-bench-v1` (split `val_5k`, 5000 textos sintéticos em português), configuração padrão, modelo `pt_core_news_sm`:

| | Antes das regras acima | Atual |
| --- | --- | --- |
| Linhas anonimizadas corretamente | 64% | **86,2%** |
| Entidades ocultadas | 87% | **95,5%** |
| Placeholders sobre o gabarito | 72% | **83,3%** |
| PIS / cartão / telefone | 7% / 10% / 71% | 100% / 100% / 99,4% |
| Pessoa / local / endereço | 97,7% / 78% / 69% | 98,8% / 89,7% / 75,4% |
| RG, CPF, CEP, data, e-mail | 98–100% | 100% |

As regras foram ajustadas olhando apenas as linhas 0–2499. Nas linhas 2500–4999, nunca inspecionadas, o resultado foi praticamente o mesmo (86,1% nas linhas não vistas, 86,2% na base inteira), o que indica que elas não foram decoradas para a base. Os conjuntos `evaluation/cases_*.jsonl` não pioraram em nenhuma métrica.

Boa parte do que ainda falha vem do gabarito, e não do motor:

- números soltos anotados como número do imóvel (anos, "2069 dias");
- nomes e lugares reais que a base não marcou, que o motor oculta e o benchmark conta como placeholder a mais.

## Limitações e cuidados

- Nenhum sistema de detecção garante a identificação de todas as informações pessoais ou sensíveis. Podem ocorrer falsos positivos e falsos negativos.
- A substituição por marcadores não garante, isoladamente, a impossibilidade de reidentificação: informações contextuais remanescentes podem identificar uma pessoa.
- A associação de nomes parciais a pseudônimos pode gerar correspondências incorretas.
- Desabilitar categorias ou detectores pode aumentar a exposição de informações.
- Descrições em texto livre de dados sensíveis (saúde, religião, opinião política, vida sexual) só são procuradas pelo detector SLM. Na configuração padrão, apenas campos rotulados ("Religião: …") e códigos CID são ocultados como dado sensível.
- Nomes raros que aparecem sozinhos, sem título, cumprimento ou sobrenome conhecido, dependem do spaCy e podem passar. Os detectores opcionais `transformers` e `gliner` ajudam nesses casos.
- Recomenda-se revisar o texto processado antes de compartilhá-lo e restringir o acesso ao texto original e aos mapeamentos de pseudônimos.

O termo **anonimização total** identifica o modo de substituição implementado no software, e não uma garantia absoluta de irreversibilidade ou de conformidade regulatória.
