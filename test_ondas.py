import json, unittest
from datetime import datetime
import ondas as o

PRAIAS = {p['nome']: p for p in json.loads((o.AQUI / 'praias.json').read_text(encoding='utf-8'))}


def dados(notas, conf='alta', dia='2026-12-21'):
    horas = [f'{dia}T{h:02d}:00' for h in range(24)]
    n = [notas.get(h, 2.0) for h in range(24)]
    return {'horas': horas, 'sol': [[f'{dia}T05:20', f'{dia}T19:05']], 'vento': [{'vel': [8] * 24}],
            'praias': [{'nome': 'Mole', 'ponto': 0, 'nota': n, 'confianca': [conf] * 24, 'altura': [1.2] * 24,
                        'periodo': [10] * 24, 'energia': [80] * 24, 'tipo_vento': ['terral'] * 24}]}


class Fisica(unittest.TestCase):
    def test_barra_protegida_do_sul(self):
        self.assertLess(o.fator_praia(PRAIAS['Barra da Lagoa'], 170), 0.5 * o.fator_praia(PRAIAS['Joaquina'], 170))

    def test_ondulacao_de_terra_nao_chega(self):
        for p in PRAIAS.values():
            self.assertLess(o.fator_praia(p, p['frente'] + 180), 0.1)

    def test_fator_entre_0_e_1(self):
        for p in PRAIAS.values():
            for d in range(0, 360, 15):
                self.assertTrue(0 <= o.fator_praia(p, d) <= 1)

    def test_energia(self):  # Surfguru, 2026-12-21 0h: 1,8 m e 8,5 s = 2039 J e 12 kW
        self.assertAlmostEqual(o.energia_j(1.8), 2039, delta=10)
        self.assertAlmostEqual(o.potencia_kw(1.8, 8.5), 12, delta=0.5)

    def test_partes_na_ordem_principal_secundaria_vagas(self):
        h = {'swell_wave_height': [1.0], 'swell_wave_period': [10], 'swell_wave_direction': [150],
             'wind_wave_height': [0.5], 'wind_wave_period': [4], 'wind_wave_direction': [20]}
        self.assertEqual([x[2] for x in o.partes('meteofrance_wave', h, 0)], [150, 20])

    def test_quebra_cresce_com_periodo(self):
        self.assertGreater(o.altura_quebra(1, 12), o.altura_quebra(1, 7))
        self.assertEqual(o.altura_quebra(0, 7), 0)


class Nota(unittest.TestCase):
    def test_terral_melhor_que_maral(self):
        t = [o.nota(1.2, 10, 18, d, 90, 0.5) for d in (270, 0, 90)]
        self.assertEqual(t, sorted(t, reverse=True))

    def test_dia_otimo_e_dia_ruim(self):
        self.assertGreaterEqual(o.nota(1.3, 12, 8, 270, 90, 0.5), 9)
        self.assertLess(o.nota(1.3, 7, 18, 90, 90, 0.5), 5)
        self.assertEqual(o.nota(0.3, 12, 5, 270, 90, 0.5), 0)

    def test_marola_de_vento_nao_gera_aviso(self):
        self.assertLess(o.nota(1.4, 7, 4, 0, 90, 0.5), o.NOTA_AVISO)

    def test_vento_do_norte_na_media_circular(self):
        h = {}
        for m, d in zip(o.MODELOS_VENTO, (350, 10, 0)):
            h.update({f'wind_speed_10m_{m}': [10], f'wind_direction_10m_{m}': [d], f'wind_gusts_10m_{m}': [None]})
        v, d, r = o.media_vento(h, 0)
        self.assertAlmostEqual((d + 180) % 360, 180, delta=0.5)
        self.assertIsNone(r)


class Mare(unittest.TestCase):
    def test_extremos(self):
        from math import cos, pi
        hs = [f'2026-12-21T{h:02d}:00' for h in range(24)]
        e = o.extremos(hs, [0.4 * cos(2 * pi * (h - 6.5) / 12.4) for h in range(24)])
        self.assertEqual([x['tipo'] for x in e], ['seca', 'cheia', 'seca', 'cheia'][-len(e):])
        cheia = next(x for x in e if x['tipo'] == 'cheia')
        self.assertIn(cheia['hora'][11:15], ('06:2', '06:3'))


class Avisos(unittest.TestCase):
    agora = datetime(2026, 12, 21, 7, 30, tzinfo=o.FUSO)

    def test_janela_boa(self):
        j = o.janelas(dados({9: 7.5, 10: 8.2, 11: 7.1}), self.agora)
        self.assertEqual((j['2026-12-21'][0]['de'], j['2026-12-21'][0]['ate'], j['2026-12-21'][0]['nota']), ('09', '11', 8.2))
        self.assertIn('Mole', o.mensagem('2026-12-21', j['2026-12-21'], self.agora))

    def test_sem_aviso(self):
        self.assertEqual(o.janelas(dados({9: 9}), self.agora), {})                    # só 1 hora
        self.assertEqual(o.janelas(dados({21: 9, 22: 9, 23: 9}), self.agora), {})     # noite
        self.assertEqual(o.janelas(dados({5: 9, 6: 9, 7: 9}), self.agora), {})        # já passou
        self.assertEqual(o.janelas(dados({9: 9, 10: 9}, 'baixa'), self.agora), {})    # incerto

    def test_nao_repete(self):
        j = o.janelas(dados({9: 7.5, 10: 7.6}), self.agora)
        self.assertEqual(o.novos_avisos(j, {'2026-12-21': 7.4}), {})
        self.assertTrue(o.novos_avisos(j, {'2026-12-21': 6.0}))
        self.assertTrue(o.novos_avisos(j, {}))


if __name__ == '__main__':
    unittest.main()
