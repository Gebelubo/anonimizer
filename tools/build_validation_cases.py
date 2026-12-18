"""VALIDATION set: written before tuning the rules and never used to tune them.
Builds app/evaluation/cases_validation.jsonl."""
import json, sys
from build_cases import case, C, P, L, A, O

C.clear()

case("informal", "e aí, sou a priscila, tô morando em campina grande agora", ("priscila", P), ("campina grande", L))
case("informal", "o leonardo disse que chega de maceió amanhã", ("leonardo", P), ("maceió", L))
case("informal", "minha vó mora em garanhuns e meu tio em petrolina", ("garanhuns", L), ("petrolina", L))
case("informal", "fala aí matheus! passa teu número? o meu é 81 99123-4567", ("matheus", P), ("81 99123-4567", "PHONE"))
case("informal", "a professora daniela mandou o trabalho por email: daniela.prof@escola.edu.br",
     ("daniela", P), ("daniela.prof@escola.edu.br", "EMAIL"))
case("informal", "eu sou do ceará, mais precisamente de iguatu", ("ceará", L), ("iguatu", L))
case("informal", "chama o gustavo henrique pra reunião", ("gustavo henrique", P))
case("informal", "moro na rua padre cícero 88, bairro santa luzia", ("rua padre cícero 88", A), ("santa luzia", L))
case("informal", "minha irmã letícia passou em medicina em goiânia", ("letícia", P), ("goiânia", L))
case("informal", "o cpf dela é 111.444.777-35", ("111.444.777-35", "CPF"))
case("formal", "Declaro que Renata Albuquerque Lins, residente em Olinda/PE, compareceu ao exame.",
     ("Renata Albuquerque Lins", P), ("Olinda/PE", L))
case("formal", "O Sr. Geraldo Magela solicitou revisão do benefício.", ("Geraldo Magela", P))
case("formal", "Fornecedor: Distribuidora Nordeste Alimentos Ltda, sediada em Mossoró.",
     ("Distribuidora Nordeste Alimentos Ltda", O), ("Mossoró", L))
case("formal", "Assinado: Cláudio Roberto Farias", ("Cláudio Roberto Farias", P))
case("formal", "A audiência de Otávio Bastos foi remarcada para 22/09/2025.", ("Otávio Bastos", P), ("22/09/2025", "DATE"))
case("formal", "Rua Barão de Studart, 2360, Aldeota, Fortaleza - CE, 60120-002",
     ("Rua Barão de Studart, 2360", A), ("Aldeota", L), ("Fortaleza - CE", L), ("60120-002", "CEP"))
case("formal", "Encaminhamos a documentação de Simone Tavares e Jorge Luiz Pinheiro.",
     ("Simone Tavares", P), ("Jorge Luiz Pinheiro", P))
case("formal", "Telefone para contato: +55 (11) 3333-4444.", ("+55 (11) 3333-4444", "PHONE"))
case("all_caps", "REQUERENTE: ANTONIA MARIA DE JESUS, BRASILEIRA, VIÚVA", ("ANTONIA MARIA DE JESUS", P))
case("all_caps", "LOCAL DE NASCIMENTO: CAMPOS DOS GOYTACAZES", ("CAMPOS DOS GOYTACAZES", L))
case("ambiguous", "A Aurora Mendes vai coordenar o projeto.", ("Aurora Mendes", P))
case("ambiguous", "Vamos passar o carnaval em Bonito.", ("Bonito", L))
case("ambiguous", "Clara Nunes era uma grande cantora.", ("Clara Nunes", P))
case("ambiguous", "A Margarida trouxe flores para a mesa.", ("Margarida", P))
case("ambiguous", "Fomos de carro até Palmas.", ("Palmas", L))
case("trap", "A aurora boreal é um espetáculo da natureza.")
case("trap", "Que dia bonito para caminhar!")
case("trap", "As palmas ecoaram no teatro.")
case("trap", "O documento foi enviado para análise jurídica.")
case("trap", "Coloque a margarida no vaso com água.")
case("trap", "Na próxima semana teremos treinamento obrigatório.")
case("trap", "Estamos em busca de novos talentos para a equipe.")
case("trap", "O jardim tem rosas, margaridas e violetas.")
case("trap", "A tabela mostra os custos de janeiro a março.")
case("mixed", "Gabriela Duarte (gabi.duarte@gmail.com) e Rafael Lima vão para Recife.",
     ("Gabriela Duarte", P), ("gabi.duarte@gmail.com", "EMAIL"), ("Rafael Lima", P), ("Recife", L))
case("mixed", "Depois da consulta, o Dr. Henrique Sales encaminhou a paciente Lúcia ao Hospital Albert Einstein.",
     ("Henrique Sales", P), ("Lúcia", P), ("Hospital Albert Einstein", O))
case("mixed", "Sou estudante, me chamo Caio e moro em Parnaíba, no Piauí.", ("Caio", P), ("Parnaíba", L), ("Piauí", L))
case("mixed", "A encomenda para Tânia Moura vai para Av. Beira Mar, 3000, apto 1201.",
     ("Tânia Moura", P), ("Av. Beira Mar, 3000, apto 1201", A))
case("mixed", "Ligue para a Sônia no (88) 99777-1234 ou passe em Iguatu.",
     ("Sônia", P), ("(88) 99777-1234", "PHONE"), ("Iguatu", L))
case("mixed", "Agradeço a Deus, à minha família e ao meu orientador, Prof. Marcelo Queiroz.", ("Marcelo Queiroz", P))

if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        for i, c in enumerate(C, 1):
            f.write(json.dumps({"id": i, **c}, ensure_ascii=False) + "\n")
    print(len(C), "cases")
