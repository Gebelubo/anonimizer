"""VALIDATION set for v5 categories (credentials, codes, labeled fields, sensitive data).
Written before the v5 rules were tuned on anything but the developer's own examples;
run once at the end. Builds app/evaluation/cases_validation_v5.jsonl."""
import json, sys
from build_cases import case, C, P, L, A, O

C.clear()
case("credentials", "Login: joao.silva | Senha: Tr0ub4dor&3", ("joao.silva", "USERNAME"), ("Tr0ub4dor&3", "SECRET"))
case("credentials", "Seu código de verificação é 482913. Não compartilhe.", ("482913", "SECRET"))
case("credentials", "PIN do cartão: 0451", ("0451", "SECRET"))
case("credentials", "export OPENAI_API_KEY=sk-proj-AbC123dEf456GhI789jKl012MnO345pQr678", ("sk-proj-AbC123dEf456GhI789jKl012MnO345pQr678", "SECRET"))
case("credentials", "Token de acesso: ghp_Z8x7Y6w5V4u3T2s1R0q9P8o7N6m5L4k3J2i1", ("ghp_Z8x7Y6w5V4u3T2s1R0q9P8o7N6m5L4k3J2i1", "SECRET"))
case("credentials", "O MAC do notebook é A4:5E:60:C2:11:9B.", ("A4:5E:60:C2:11:9B", "MAC_ADDRESS"))
case("credentials", "CVV: 291 / validade 11/27", ("291", "SECRET"))
case("codes", "Protocolo de atendimento: 2025.0938.11472", ("2025.0938.11472", "INTERNAL_ID"))
case("codes", "Número da apólice: AP-55120934", ("AP-55120934", "INTERNAL_ID"))
case("codes", "Matrícula do aluno: 20231045887", ("20231045887", "INTERNAL_ID"))
case("codes", "A Dra. Renata Lopes (CRM-SP 145233) assinou o laudo.", ("Renata Lopes", P), ("CRM-SP 145233", "PROFESSIONAL_ID"))
case("codes", "Pedido OS-88213 aberto para o chassi 9BD17106G85234719.", ("OS-88213", "INTERNAL_ID"), ("9BD17106G85234719", "VEHICLE_ID"))
case("codes", "Advogado: Marcelo Prado, OAB/RJ 98.765", ("Marcelo Prado", P), ("OAB/RJ 98.765", "PROFESSIONAL_ID"))
case("fields", "Estado civil: solteiro; Nacionalidade: brasileira", ("solteiro", "PERSONAL_DATA"), ("brasileira", "PERSONAL_DATA"))
case("fields", "• Nome do responsável: Cláudia Ribeiro", ("Cláudia Ribeiro", P))
case("fields", "Celular: 11 99876 5544", ("11 99876 5544", "PHONE"))
case("fields", "Renda mensal: R$ 4.200,00", ("R$ 4.200,00", "MONEY"))
case("sensitive", "Diagnóstico: transtorno bipolar tipo I", ("transtorno bipolar tipo I", "SENSITIVE"))
case("sensitive", "Religião: Evangélica", ("Evangélica", "SENSITIVE"))
case("sensitive", "Medicamentos: Sertralina 50 mg, Clonazepam 2 mg", ("Sertralina 50 mg, Clonazepam 2 mg", "SENSITIVE"))
case("sensitive", "O laudo cita CID F32.2 e acompanhamento psiquiátrico.", ("CID F32.2", "SENSITIVE"))
case("location", "Coordenadas da residência: -23.550520, -46.633308", ("-23.550520, -46.633308", "COORDINATES"))
case("trap", "A norma ISO-9001 e a vacina COVID-19 foram citadas.")
case("trap", "Versão do sistema: 2.4.1", ignore=("2.4.1",))
case("trap", "Senha forte é aquela com letras, números e símbolos.")
case("trap", "O total do pedido foi de R$ 89,90.")
case("trap", "Ana: chego em 10 minutos", ("Ana", P))

if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        for i, c in enumerate(C, 1):
            f.write(json.dumps({"id": i, **c}, ensure_ascii=False) + "\n")
    print(len(C), "cases")
