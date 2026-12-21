# Ondas Floripa

Previsão de surfe para 14 praias de Florianópolis, com nota de 0 a 10 por hora e aviso quando o mar fica bom.

**Página:** https://eduardomschmitzz-collab.github.io/ondas-floripa/

Não é avaliação de segurança: confira o mar e a sinalização dos guarda-vidas antes de entrar.

## Como funciona

A cada hora, uma tarefa do GitHub roda `ondas.py`, que:

1. baixa 4 modelos de onda, 3 de vento e o nível do mar (Open-Meteo);
2. calcula quanto de cada ondulação chega a cada praia, usando o contorno real da costa (OpenStreetMap);
3. estima a altura na arrebentação (Komar e Gaughan) e a energia da onda por m² de mar, em joules;
4. dá a nota: tamanho, vento, período e, com peso pequeno, maré;
5. publica a página e manda o aviso, se houver 2 horas seguidas com nota 7 ou mais, de dia, hoje ou amanhã.

A confiança cai quando os modelos discordam ou quando o dia está longe.

## Ajustar

- Tamanho ideal e nota do aviso: `IDEAL` e `NOTA_AVISO`, no começo de `ondas.py`.
- Praia que sempre quebra maior ou menor que o previsto: `ajuste` em `praias.json` (1.0 = sem ajuste).
- Os registros do mar real ficam em Issues e servem de base para esse ajuste.

## Aviso no WhatsApp

Usa o CallMeBot, um serviço de terceiros. Precisa dos segredos `CALLMEBOT_FONE` e `CALLMEBOT_CHAVE` em Settings > Secrets and variables > Actions. Sem eles, nada é enviado.

## Rodar no computador

    python3 -m unittest -q
    python3 ondas.py
    python3 -m http.server -d site 8010

Dados: Open-Meteo (CC BY 4.0) e colaboradores do OpenStreetMap (ODbL).
