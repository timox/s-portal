"""Tests de la logique pure de dns_check (aucun accès réseau)."""
import dns_check as d

PUB, INT = '203.0.113.10', '10.0.0.5'


def rr(name, typ, *vals):
    return {'name': name, 'type': typ, 'records': [{'content': v, 'disabled': False} for v in vals]}


def test_exposed_names_a_et_cname_dans_la_zone():
    rrsets = [rr('portail.example.org.', 'A', PUB), rr('alias.example.org.', 'CNAME', 'portail.example.org.'),
              rr('autre.example.org.', 'A', '198.51.100.7'), rr('ext.example.org.', 'CNAME', 'hors.zone.net.'),
              rr('_acme-challenge.portail.example.org.', 'TXT', '"x"')]
    assert d.exposed_names(rrsets, PUB) == ['alias.example.org', 'portail.example.org']


def test_exposed_names_boucle_cname_ne_boucle_pas():
    rrsets = [rr('a.example.org.', 'CNAME', 'b.example.org.'), rr('b.example.org.', 'CNAME', 'a.example.org.')]
    assert d.exposed_names(rrsets, PUB) == []


def test_api_view_acme_challenge():
    rrsets = [rr('portail.example.org.', 'A', PUB), rr('_acme-challenge.portail.example.org.', 'CNAME', 'x.zone.net.')]
    v = d.api_view(rrsets, 'portail.example.org')
    assert v['A'] == [PUB] and v['acme_challenge'] == ['x.zone.net.']


def _pub(reachable, *values):
    return {'reachable': reachable, 'values': list(values)}


OK = {'reachable': True, 'values': [INT]}
ROUTED = {'connected': True, 'reachable': True, 'http_status': 302}
CONTROL = {'connected': True, 'reachable': False, 'http_status': 0}  # Kemp ferme sans réponse un nom inconnu
DROPPED = {'connected': True, 'reachable': False, 'http_status': 0}


def test_classify_ok():
    assert d.classify(PUB, INT, _pub(True, PUB), OK, ROUTED, CONTROL) == ([], 'ok')


def test_classify_non_publie_alors_que_l_api_le_decrit():
    f, st = d.classify(PUB, INT, _pub(True), OK, ROUTED, CONTROL)
    assert f == ['not_published'] and st == 'missing'


def test_classify_resolveur_public_muet_pas_de_constat():
    assert d.classify(PUB, INT, _pub(False), OK, ROUTED, CONTROL) == ([], 'ok')


def test_classify_wrong_target_et_interne():
    f, st = d.classify(PUB, INT, _pub(True, '1.2.3.4'), {'reachable': True, 'values': ['9.9.9.9']}, ROUTED, CONTROL)
    assert f == ['wrong_target', 'internal_wrong_target'] and st == 'diverge'


def test_split_brain_interne_muet_pas_de_constat():
    assert d.classify(PUB, INT, _pub(True, PUB), {'reachable': False, 'values': []}, ROUTED, CONTROL)[0] == []


def test_kemp_no_route_connexion_fermee_sans_reponse():
    assert d.kemp_no_route(DROPPED, CONTROL) is True
    assert d.kemp_no_route(ROUTED, CONTROL) is False


def test_kemp_no_route_vip_injoignable_pas_de_verdict_sur_le_nom():
    down = {'connected': False, 'reachable': False}
    assert d.kemp_no_route(down, down) is False


def test_dig_refuse_les_options_et_noms_invalides():
    for bad in ('-x', 'a b.example.org', 'a.example.org;ls'):
        try:
            d.dig('ns1.example.org', bad, 'A')
        except ValueError:
            continue
        raise AssertionError(bad)


def _doh_reponse(monkeypatch, body):
    import io
    import json as j
    monkeypatch.setattr(d.urllib.request, 'urlopen', lambda req, timeout: io.StringIO(j.dumps(body)))


def test_doh_a_txt_et_nxdomain(monkeypatch):
    url = 'https://resolver.example/resolve'
    _doh_reponse(monkeypatch, {'Status': 0, 'Answer': [{'type': 5, 'data': 'x.example.org.'}, {'type': 1, 'data': PUB}]})
    assert d.doh(url, 'a.example.org', 'A') == (True, [PUB])
    _doh_reponse(monkeypatch, {'Status': 0, 'Answer': [{'type': 16, 'data': '"valeur"'}]})
    assert d.doh(url, 'a.example.org', 'TXT') == (True, ['valeur'])
    _doh_reponse(monkeypatch, {'Status': 3})
    assert d.doh(url, 'a.example.org', 'A') == (True, [])
    _doh_reponse(monkeypatch, {'Status': 2})
    assert d.doh(url, 'a.example.org', 'A') == (False, [])


def test_doh_refuse_http_clair_et_nom_invalide():
    for url, name in (('http://resolver.example/resolve', 'a.example.org'), ('https://r.example/resolve', '-bad.example.org')):
        try:
            d.doh(url, name, 'A')
        except ValueError:
            continue
        raise AssertionError('accepté: %r %r' % (url, name))


def test_record_to_create_ok():
    r = d.record_to_create([rr('autre.example.org.', 'A', PUB)], 'example.org', 'Nouveau.Example.org', PUB)
    assert r['name'] == 'nouveau.example.org.' and r['type'] == 'A' and r['records'][0]['content'] == PUB


def test_record_to_create_refuse_sans_ecraser():
    existants = [rr('nouveau.example.org.', 'TXT', '"x"')]
    for fqdn, statut in (('nouveau.example.org', 409), ('example.org', 400), ('autre.zone.net', 400),
                         ('*.example.org', 400), ('-bad.example.org', 400), ('a b.example.org', 400)):
        try:
            d.record_to_create(existants, 'example.org', fqdn, PUB)
        except d.RecordError as e:
            assert e.status == statut, (fqdn, e.status)
            continue
        raise AssertionError('accepté: %r' % fqdn)
