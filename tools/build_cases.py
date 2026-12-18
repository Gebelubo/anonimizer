"""Builds app/evaluation/cases_dev.jsonl (development set: used to tune the rules).
Each case: text, expected entities (exact text + type) and optional neutral spans
("ignore") that are not counted as errors if masked."""
import json, sys

P, L, A, O = "PERSON", "LOCATION", "ADDRESS", "ORGANIZATION"
C = []


def case(category, text, *ents, ignore=()):
    for t, _ in ents:
        assert t in text, (t, text)
    C.append({"category": category, "text": text, "entities": [{"text": t, "type": ty} for t, ty in ents],
              "ignore": list(ignore)})


# ------------------------------------------------------------ informal / minúsculas
case("informal", "Olá meu nome é Gabriel e moro em fortaleza", ("Gabriel", P), ("fortaleza", L))
case("informal", "oi, aqui é a ana clara, moro em teresina-PI e meu zap é 86 99988-7766",
     ("ana clara", P), ("teresina-PI", L), ("86 99988-7766", "PHONE"))
case("informal", "meu nome é joão pedro e sou de recife", ("joão pedro", P), ("recife", L))
case("informal", "me chamo lucas oliveira, tenho 23 anos e moro em belo horizonte",
     ("lucas oliveira", P), ("belo horizonte", L))
case("informal", "ontem falei com a juliana sobre o projeto", ("juliana", P))
case("informal", "vou pra são paulo semana que vem visitar o pedro", ("são paulo", L), ("pedro", P))
case("informal", "a bruna e o rafael vão casar em natal", ("bruna", P), ("rafael", P), ("natal", L))
case("informal", "sou o carlos, gerente da loja", ("carlos", P))
case("informal", "nasci em sobral mas moro em maracanaú há 10 anos", ("sobral", L), ("maracanaú", L))
case("informal", "manda mensagem pro felipe no 11 98765-4321", ("felipe", P), ("11 98765-4321", "PHONE"))
case("informal", "eu e a camila moramos no bairro aldeota", ("camila", P), ("aldeota", L))
case("informal", "minha mãe, dona francisca, mora em caucaia", ("francisca", P), ("caucaia", L))
case("informal", "conversei com o thiago e com a larissa hoje cedo", ("thiago", P), ("larissa", P))
case("informal", "meu email é gabriel.souza99@gmail.com, qualquer coisa me chama",
     ("gabriel.souza99@gmail.com", "EMAIL"))
case("informal", "o endereço é rua dos pinheiros 455 apto 12, pinheiros, são paulo",
     ("rua dos pinheiros 455 apto 12", A), ("pinheiros", L), ("são paulo", L))
case("informal", "tô em curitiba até sexta, depois volto pra florianópolis", ("curitiba", L), ("florianópolis", L))
case("informal", "fala com o vinícius, ele sabe", ("vinícius", P))
case("informal", "meu cpf é 52998224725 e o rg 12.345.678-9", ("52998224725", "CPF"), ("12.345.678-9", "RG"))

# ------------------------------------------------------------ formal
case("formal", "Eu, Maria Fernanda Souza, brasileira, portadora do CPF 529.982.247-25, residente na Rua das Flores, 123, em Fortaleza/CE, declaro para os devidos fins.",
     ("Maria Fernanda Souza", P), ("529.982.247-25", "CPF"), ("Rua das Flores, 123", A), ("Fortaleza/CE", L))
case("formal", "Prezado Sr. Roberto Almeida, informamos que sua solicitação foi aprovada.", ("Roberto Almeida", P))
case("formal", "A Dra. Patrícia Gomes atenderá na Clínica Vida Plena, Av. Santos Dumont, 1500, sala 302.",
     ("Patrícia Gomes", P), ("Clínica Vida Plena", O), ("Av. Santos Dumont, 1500, sala 302", A))
case("formal", "Contrato firmado entre Construtora Horizonte Ltda, CNPJ 11.222.333/0001-81, e José Carlos de Oliveira.",
     ("Construtora Horizonte Ltda", O), ("11.222.333/0001-81", "CNPJ"), ("José Carlos de Oliveira", P))
case("formal", "Paciente: Antônio Ferreira Lima, nascido em 14/03/1958, natural de Juazeiro do Norte.",
     ("Antônio Ferreira Lima", P), ("14/03/1958", "DATE"), ("Juazeiro do Norte", L))
case("formal", "Atenciosamente,\nCarla Mendes\nRecursos Humanos\ncarla.mendes@empresa.com.br\n(85) 3456-7890",
     ("Carla Mendes", P), ("carla.mendes@empresa.com.br", "EMAIL"), ("(85) 3456-7890", "PHONE"))
case("formal", "O requerente, Francisco das Chagas Silva, reside no município de Quixadá, Ceará.",
     ("Francisco das Chagas Silva", P), ("Quixadá", L), ("Ceará", L))
case("formal", "Encaminho o currículo de Beatriz Nogueira para a vaga de analista.", ("Beatriz Nogueira", P))
case("formal", "Reunião com Eduardo Martins e Fernanda Rocha na sede da Petrobras no Rio de Janeiro.",
     ("Eduardo Martins", P), ("Fernanda Rocha", P), ("Rio de Janeiro", L), ignore=("Petrobras",))
case("formal", "Testemunha: Luiz Henrique Barbosa, RG 23.456.789-0, CPF 123.456.789-09.",
     ("Luiz Henrique Barbosa", P), ("23.456.789-0", "RG"), ("123.456.789-09", "CPF"))
case("formal", "O veículo de placa ABC1D23 pertence a Marcos Vinícius Teixeira.",
     ("ABC1D23", "LICENSE_PLATE"), ("Marcos Vinícius Teixeira", P))
case("formal", "Data de nascimento: 3 de maio de 1990. Naturalidade: Campina Grande/PB.",
     ("3 de maio de 1990", "DATE"), ("Campina Grande/PB", L))
case("formal", "Fica nomeada a servidora Ana Paula Cavalcanti para o cargo de coordenadora.", ("Ana Paula Cavalcanti", P))
case("formal", "Endereço: Travessa São José, 45, Centro, Juazeiro - BA, CEP 48900-000.",
     ("Travessa São José, 45", A), ("Centro", L), ("Juazeiro - BA", L), ("48900-000", "CEP"))
case("formal", "O Sr. Paulo Roberto e a Sra. Helena Duarte compareceram à audiência.", ("Paulo Roberto", P), ("Helena Duarte", P))
case("formal", "Pagamento via cartão 4111 1111 1111 1111 em nome de Ricardo Nunes.", ("4111 1111 1111 1111", "CREDIT_CARD"), ("Ricardo Nunes", P))
case("formal", "Acesso registrado do IP 192.168.10.25 pelo usuário Rodrigo Pacheco.", ("192.168.10.25", "IP"), ("Rodrigo Pacheco", P))

# ------------------------------------------------------------ maiúsculas
case("all_caps", "NOME: JOSÉ DA SILVA SANTOS, RESIDENTE EM SÃO PAULO", ("JOSÉ DA SILVA SANTOS", P), ("SÃO PAULO", L))
case("all_caps", "CLIENTE: MARIA APARECIDA DOS SANTOS - CPF 529.982.247-25", ("MARIA APARECIDA DOS SANTOS", P), ("529.982.247-25", "CPF"))
case("all_caps", "ENTREGAR PARA CARLOS EDUARDO NA AV PAULISTA 1000", ("CARLOS EDUARDO", P), ("AV PAULISTA 1000", A))

# ------------------------------------------------------------ nomes que são cidades / palavras
case("ambiguous", "Mariana Souza mora em Mariana, MG.", ("Mariana Souza", P), ("Mariana, MG", L))
case("ambiguous", "Vitória Ramos viajou para Vitória ontem.", ("Vitória Ramos", P), ("Vitória", L))
case("ambiguous", "A Rosa Maria chegou cedo.", ("Rosa Maria", P))
case("ambiguous", "Conversei com a Glória sobre o contrato.", ("Glória", P))
case("ambiguous", "Natal é a capital do Rio Grande do Norte.", ("Natal", L), ("Rio Grande do Norte", L))
case("ambiguous", "O Paulo foi para Paulo Afonso.", ("Paulo", P), ("Paulo Afonso", L))
case("ambiguous", "Socorro Lima é a nova diretora.", ("Socorro Lima", P))
case("ambiguous", "Fui a Esperança visitar a família.", ("Esperança", L))
case("ambiguous", "Conceição, venha cá!", ("Conceição", P))
case("ambiguous", "Moro em Serra, no Espírito Santo.", ("Serra", L), ("Espírito Santo", L))
case("ambiguous", "Isabel nasceu em Santa Isabel.", ("Isabel", P), ("Santa Isabel", L))

# ------------------------------------------------------------ armadilhas (sem dados pessoais)
case("trap", "Feliz natal! Comprei uma camisa rosa e visitei a fortaleza medieval.")
case("trap", "A esperança é a última que morre.")
case("trap", "O paciente apresentou melhora e recebeu alta.")
case("trap", "A serra estava coberta de neblina pela manhã.")
case("trap", "Hoje o sol está forte e o mar está calmo.")
case("trap", "Precisamos de um bom planejamento para o próximo trimestre.")
case("trap", "A vitória do time foi comemorada por todos.")
case("trap", "O cristal da taça trincou.")
case("trap", "Pedra que rola não cria limo.")
case("trap", "Ministério da Saúde divulga novo boletim.", ignore=("Ministério da Saúde",))
case("trap", "O Brasil exporta café para a Europa.", ignore=("Brasil", "Europa"))
case("trap", "Clique em Salvar e depois em Enviar para concluir.")
case("trap", "A reunião será na sala 3 às 14h.")
case("trap", "Bom dia! Tudo bem com vocês?")
case("trap", "A rua estava alagada depois da chuva.")
case("trap", "Graças a Deus deu tudo certo.")
case("trap", "Os valores serão pagos em 3 parcelas de 250 reais.")
case("trap", "O relatório final ficou excelente.")
case("trap", "Coloquei a planta perto da luz da janela.")
case("trap", "A mesa de centro é de madeira maciça.")

# ------------------------------------------------------------ mistos e repetições
case("mixed", "Pedro Henrique ligou. Depois, o Pedro mandou um e-mail para pedro.h@outlook.com.",
     ("Pedro Henrique", P), ("Pedro", P), ("pedro.h@outlook.com", "EMAIL"))
case("mixed", "Larissa Costa (larissa.costa@uol.com.br, 21 99876-5432) mora em Niterói.",
     ("Larissa Costa", P), ("larissa.costa@uol.com.br", "EMAIL"), ("21 99876-5432", "PHONE"), ("Niterói", L))
case("mixed", "Prezados, segue em anexo o laudo do paciente Raimundo Nonato, internado no Hospital São Lucas.",
     ("Raimundo Nonato", P), ("Hospital São Lucas", O))
case("mixed", "O aluno Kauã Ribeiro, filho de Sandra Ribeiro, estuda no Colégio Militar de Fortaleza.",
     ("Kauã Ribeiro", P), ("Sandra Ribeiro", P), ("Colégio Militar de Fortaleza", O))
case("mixed", "Transferência de R$ 500,00 para Thaís Moreira, chave pix 98765432100.",
     ("Thaís Moreira", P), ignore=("98765432100",))
case("mixed", "Quem atendeu foi a Jéssica, do suporte. Ela pediu meu telefone: (31) 98888-7777.",
     ("Jéssica", P), ("(31) 98888-7777", "PHONE"))
case("mixed", "Os vizinhos Antônio e Raimunda reclamaram do barulho.", ("Antônio", P), ("Raimunda", P))
case("mixed", "Acompanhe em https://meusite.com.br/perfil/joaosilva", ("https://meusite.com.br/perfil/joaosilva", "URL"))
case("mixed", "Estive em Manaus, Belém e Macapá em março.", ("Manaus", L), ("Belém", L), ("Macapá", L))
case("mixed", "A Ana e o Bruno trabalham na Padaria Pão Quente Ltda, em Caruaru.",
     ("Ana", P), ("Bruno", P), ("Padaria Pão Quente Ltda", O), ("Caruaru", L))
case("mixed", "Entrevistado: Francisco Wellington; local: Crato-CE; data: 12/08/2023.",
     ("Francisco Wellington", P), ("Crato-CE", L), ("12/08/2023", "DATE"))
case("mixed", "Ela disse: 'meu nome é Kelly e eu moro em Sobral'.", ("Kelly", P), ("Sobral", L))
case("mixed", "Prontuário 4471: paciente Edson Arantes, 54 anos, morador do bairro Messejana.",
     ("4471", "INTERNAL_ID"), ("Edson Arantes", P), ("Messejana", L))
case("mixed", "Em Fortaleza, a Iracema Bezerra abriu uma loja.", ("Fortaleza", L), ("Iracema Bezerra", P))
case("mixed", "Wesley e Kauane chegaram de Juazeiro.", ("Wesley", P), ("Kauane", P), ("Juazeiro", L))

# ------------------------------------------------------------ Brazilian documents
case("documents", "CNH nº 10000000091, categoria B, de Paulo Sérgio Lima.", ("10000000091", "CNH"), ("Paulo Sérgio Lima", P))
case("documents", "PIS/PASEP: 220.09643.16-9", ("220.09643.16-9", "PIS"))
case("documents", "Processo nº 7647994-86.2026.8.10.0324, autor: Jair Bezerra.", ("7647994-86.2026.8.10.0324", "LEGAL_PROCESS"), ("Jair Bezerra", P))
case("documents", "Título de eleitor 265084372879, zona 12.", ("265084372879", "VOTER_ID"))
case("documents", "Cartão do SUS 764805581808744", ("764805581808744", "CNS"))
case("documents", "Depositar na agência 1234-5, conta corrente 12345-6.", ("1234-5", "BANK_ACCOUNT"), ("12345-6", "BANK_ACCOUNT"))
case("documents", "Chave pix: 123e4567-e89b-12d3-a456-426614174000", ("123e4567-e89b-12d3-a456-426614174000", "PIX_KEY"))
case("documents", "Passaporte AB123456 emitido em Brasília.", ("AB123456", "PASSPORT"), ("Brasília", L))
case("documents", "CPF 111.222.333-44 (digitado errado) do cliente.", ("111.222.333-44", "CPF"))
# v5: order numbers are internal codes (the "codes" category can be switched off)
case("documents", "O pedido 12345678901 foi enviado em 2024 por R$ 1.500,00.", ("12345678901", "INTERNAL_ID"))
case("documents", "Ligue no 0800 123 4567 para o SAC.", ignore=("0800 123 4567",))
case("documents", "CEP 01310-100, São Paulo - SP", ("01310-100", "CEP"), ("São Paulo - SP", L))

if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        for i, c in enumerate(C, 1):
            f.write(json.dumps({"id": i, **c}, ensure_ascii=False) + "\n")
    print(len(C), "cases")
