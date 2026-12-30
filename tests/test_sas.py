"""Tests du Sas : masquage, restauration, flux et passerelle compatible OpenAI."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from sas import passerelle as p
from sas.coffre import Coffre, RestaurationFlux
from sas.detection import Detecteur, iban_valide, luhn, nir_valide

DET = Detecteur()
TEXTE = ("Mme Aïssatou N'Diaye-Kerbrat, née le 14/03/1987, NIR 2 87 03 75 056 123 42, 06 12 34 56 78, "
         "a.ndiaye@exemple.fr, IBAN FR76 3000 6000 0112 3456 7890 189.")
SECRETS = ["Aïssatou", "Kerbrat", "14/03/1987", "2 87 03", "06 12 34", "exemple.fr", "3000 6000"]


def test_cles():
    assert iban_valide("FR76 3000 6000 0112 3456 7890 189") and not iban_valide("FR76 3000 6000 0112 3456 7890 188")
    assert luhn("732 829 320 00074") and not luhn("732 829 320 00075")
    corps = "1850319004123"
    assert nir_valide(f"185032A004123{97 - int(corps) % 97:02d}")  # Corse-du-Sud


def test_aller_retour():
    c = Coffre(DET)
    m = c.masque([TEXTE])[0]
    assert not [s for s in SECRETS if s in m]
    assert c.restaure(m) == TEXTE


def test_nir_a_cle_fausse_masque_quand_annonce():
    assert "2 87 03" not in Coffre(DET).masque(["Numéro de sécurité sociale : 2 87 03 75 056 123 99"])[0]


def test_jeton_deforme_par_le_llm():
    c = Coffre(DET)
    c.masque(["Mme Solène Vautrin"])
    for j in ("[PERSONNE_1]", "[personne 1]", "[ PERSONNE-1 ]", r"[PERSONNE\_1]"):
        assert c.restaure(j) == "Solène Vautrin"
    assert c.restaure("[PERSONNE_9]") == "[PERSONNE_9]"


def test_jeton_deja_present_dans_le_document():
    t = "Le modèle contient [PERSONNE_1]. Mme Solène Vautrin signe."
    c = Coffre(DET)
    assert c.restaure(c.masque([t])[0]) == t


def test_flux_coupe_partout():
    c = Coffre(DET)
    c.masque(["Mme Solène Vautrin"])
    rep = "Bonjour [PERSONNE_1], voir [1] et tab[0"
    for n in range(1, 12):
        f = RestaurationFlux(c)
        assert "".join(f.ajoute(rep[i:i + n]) for i in range(0, len(rep), n)) + f.termine() == "Bonjour Solène Vautrin, voir [1] et tab[0"


@pytest.fixture
def amont(monkeypatch):
    """Faux LLM distant qui enregistre exactement ce qui sort du Sas."""
    recu = {}

    def repond(req):
        recu["corps"] = req.content.decode()
        jeton = "[PERSONNE_1]"
        if json.loads(req.content).get("stream"):
            bouts = [{"content": "Vu avec [PERS"}, {"content": "ONNE_1]."},
                     {"tool_calls": [{"index": 0, "function": {"name": "mail", "arguments": '{"a":"[PERSO'}}]},
                     {"tool_calls": [{"index": 0, "function": {"arguments": 'NNE_1]"}'}}]}]
            ev = [{"choices": [{"index": 0, "delta": d, "finish_reason": None}]} for d in bouts]
            ev.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
            return httpx.Response(200, text="".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n")
        return httpx.Response(200, json={"choices": [{"index": 0, "message": {"role": "assistant", "content": f"Vu avec {jeton}.",
            "tool_calls": [{"id": "x", "type": "function", "function": {"name": "mail", "arguments": json.dumps({"a": jeton})}}]}}]})

    monkeypatch.setattr(p, "AMONT", "http://llm.test/v1")
    monkeypatch.setattr(p, "http", httpx.AsyncClient(transport=httpx.MockTransport(repond)))
    return recu


def corps(**k):
    return {"model": "m", "messages": [{"role": "user", "content": TEXTE}], **k}


def test_rien_ne_sort_en_clair(amont):
    r = TestClient(p.app).post("/v1/chat/completions", json=corps(user="aissatou@exemple.fr", metadata={"x": "Kerbrat"}))
    assert r.status_code == 200
    sorti = json.dumps(json.loads(amont["corps"]), ensure_ascii=False)
    assert not [s for s in SECRETS if s in sorti]
    m = r.json()["choices"][0]["message"]
    assert m["content"] == "Vu avec Aïssatou N'Diaye-Kerbrat."
    assert json.loads(m["tool_calls"][0]["function"]["arguments"]) == {"a": "Aïssatou N'Diaye-Kerbrat"}


def test_flux_et_outils(amont):
    r = TestClient(p.app).post("/v1/chat/completions", json=corps(stream=True))
    ev = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: {")]
    deltas = [c["delta"] for e in ev for c in e["choices"]]
    assert "".join(d.get("content") or "" for d in deltas) == "Vu avec Aïssatou N'Diaye-Kerbrat."
    args = "".join(a["function"].get("arguments", "") for d in deltas for a in d.get("tool_calls", []))
    assert json.loads(args) == {"a": "Aïssatou N'Diaye-Kerbrat"}


def test_historique_coherent(amont):
    msgs = [{"role": "user", "content": "Mme Solène Vautrin arrive."}, {"role": "assistant", "content": "Bien noté."},
            {"role": "user", "content": "Écris à Vautrin."}]
    TestClient(p.app).post("/v1/chat/completions", json={"model": "m", "messages": msgs})
    sortis = [m["content"] for m in json.loads(amont["corps"])["messages"]]
    assert "Vautrin" not in " ".join(sortis) and "[PERSONNE_1_NOM]" in sortis[-1]


@pytest.mark.parametrize("mauvais", [
    {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:"}}]}]},
    {"messages": [{"role": "user", "content": {"a": "Mme Vautrin"}}]},
    {"messages": [{"role": "user", "content": "ok"}], "response_format": {"type": "json_object"}},
    {"messages": []}, {"messages": ["texte"]},
])
def test_refuse_ce_qu_il_ne_sait_pas_masquer(amont, mauvais):
    assert TestClient(p.app).post("/v1/chat/completions", json=mauvais).status_code in (400, 422)
    assert "corps" not in amont


def test_donnee_dans_un_schema_d_outil_bloquee(amont):
    outil = {"type": "function", "function": {"name": "f", "parameters": {"enum": ["a.ndiaye@exemple.fr"]}}}
    assert TestClient(p.app).post("/v1/chat/completions", json=corps(tools=[outil])).status_code == 422
    assert "corps" not in amont


def test_cle_exigee(amont, monkeypatch):
    monkeypatch.setattr(p, "CLE_SAS", "secret")
    c = TestClient(p.app)
    assert c.post("/v1/chat/completions", json=corps()).status_code == 401
    assert c.post("/v1/chat/completions", json=corps(), headers={"Authorization": "Bearer secret"}).status_code == 200


def test_journal_sans_donnees(amont, caplog):
    with caplog.at_level("INFO"):
        TestClient(p.app).post("/v1/chat/completions", json=corps())
    assert "masquage" in caplog.text and not [s for s in SECRETS if s in caplog.text]


def test_minuscules_et_noms_mots_courants():
    m = Coffre(DET).masque(["Fleur Boucher arrive lundi. salut loris, vu avec khadija hier."])[0]
    assert not [w for w in ("Fleur", "Boucher", "loris", "khadija") if w in m]


def test_phrase_ordinaire_intacte():
    t = "La rose du jardin a fané. L'accord de branche s'applique depuis mai. Priorité : Haute."
    assert Coffre(DET).masque([t]) == [t]


def test_mode_strict_retient_les_doutes(amont, monkeypatch):
    monkeypatch.setattr(p, "STRICT", True)
    c, base = TestClient(p.app), {"model": "m", "messages": [{"role": "user", "content": "vu avec perle hier"}]}
    r = c.post("/v1/chat/completions", json=base)
    assert r.status_code == 422 and r.json()["detail"]["doutes"] == ["perle"] and "corps" not in amont
    r = c.post("/v1/chat/completions", json={**base, "sas_masquer": ["perle"]})
    assert r.status_code == 200 and "perle" not in amont["corps"] and "sas_masquer" not in amont["corps"]
    assert c.post("/v1/chat/completions", json={**base, "sas_accepter_doutes": True}).status_code == 200
