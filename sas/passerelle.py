"""Passerelle compatible avec l'API OpenAI : masque à l'aller, restaure au retour.

Les requêtes ``/v1/chat/completions`` sont masquées avant d'être relayées vers un
serveur compatible OpenAI, puis les jetons sont restaurés dans la réponse ou dans
le flux. Tout contenu que le Sas ne sait pas masquer est refusé plutôt que
transmis tel quel. La table de correspondance reste en mémoire le temps de la
requête ; le journal ne contient que des comptes par type.

Variables d'environnement principales : ``SAS_UPSTREAM_URL``, ``SAS_MODEL``,
``SAS_UPSTREAM_KEY``, ``SAS_API_KEY``, ``SAS_STRICT``, ``SAS_DEMO`` et
``SAS_PACK``. Sans ``SAS_UPSTREAM_URL``, un LLM simulé répond localement pour
la démonstration.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import time
from collections import Counter
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from .coffre import Coffre, FuiteDetectee, RestaurationFlux
from .detection import Detecteur

journal = logging.getLogger("sas")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)

AMONT = os.getenv("SAS_UPSTREAM_URL", "").rstrip("/")  # ex. http://vllm:8000/v1
CLE_AMONT = os.getenv("SAS_UPSTREAM_KEY", "")
MODELE = os.getenv("SAS_MODEL", "")
CLE_SAS = os.getenv("SAS_API_KEY", "")
STRICT = os.getenv("SAS_STRICT", "0") == "1"  # refuse d'envoyer tant qu'un mot est douteux
DEMO = os.getenv("SAS_DEMO", "0") == "1"
TAILLE_MAX = int(os.getenv("SAS_MAX_BYTES", "1000000"))

# Seuls ces champs partent vers le LLM. « user », « metadata », etc. sont retirés.
CHAMPS = {"model", "temperature", "top_p", "max_tokens", "max_completion_tokens", "stream", "seed", "n",
          "presence_penalty", "frequency_penalty", "tool_choice", "parallel_tool_calls", "reasoning_effort"}
CONSIGNE = ("Le texte contient des repères entre crochets, comme [PERSONNE_1] ou [IBAN_1], qui remplacent des données "
            "confidentielles. Recopie-les exactement, sans les traduire, les modifier ni en inventer. "
            "[PERSONNE_1_NOM] et [PERSONNE_1_PRENOM] désignent la même personne que [PERSONNE_1].")

app = FastAPI(title="Sas", docs_url=None, redoc_url=None)
detecteur = Detecteur(os.getenv("SAS_PACK", "rh"))
http = httpx.AsyncClient(timeout=httpx.Timeout(180, connect=10))


def verifie_cle(req: Request):
    """Contrôle la clé d'accès au Sas lorsqu'une clé est configurée."""
    if CLE_SAS and not hmac.compare_digest(req.headers.get("authorization", "").encode(), f"Bearer {CLE_SAS}".encode()):
        raise HTTPException(401, "Clé du Sas absente ou incorrecte.")


async def lit_corps(req: Request) -> dict:
    """Lit un corps JSON borné par ``SAS_MAX_BYTES`` et vérifie qu'il s'agit d'un objet."""
    brut = b""
    async for bloc in req.stream():
        brut += bloc
        if len(brut) > TAILLE_MAX:
            raise HTTPException(413, "Requête trop volumineuse.")
    try:
        corps = json.loads(brut)
    except ValueError:
        raise HTTPException(400, "JSON invalide.")
    if not isinstance(corps, dict):
        raise HTTPException(400, "Objet JSON attendu.")
    return corps


def prepare(corps: dict, termes: list[str] = ()) -> tuple[dict, Coffre, list[str]]:
    """Construit la requête masquée. Tout contenu non pris en charge est refusé, jamais transmis tel quel.

    Arguments :
        corps: Requête OpenAI brute reçue du client.
        termes: Termes supplémentaires à masquer partout dans la requête.

    Retours :
        Requête prête à envoyer au modèle, coffre de restauration et liste des
        mots restés en clair qui pourraient être des noms.

    Lève :
        HTTPException: Si le format, un rôle ou un contenu n'est pas pris en charge.
        FuiteDetectee: Si un format à clé vérifiable subsiste après masquage.
    """
    messages = corps.get("messages")
    if not isinstance(messages, list) or not messages:
        raise HTTPException(400, "Le champ « messages » est requis.")
    for champ in ("response_format", "functions", "logit_bias", "stop"):
        if corps.get(champ):
            raise HTTPException(422, f"« {champ} » n'est pas encore pris en charge par le Sas.")
    textes: list[str] = []
    poses = []  # (objet, clé) où remettre chaque texte masqué

    def note(objet, cle):
        """Ajoute un texte à masquer et mémorise l'endroit où le réécrire."""
        if not isinstance(objet[cle], str):
            raise HTTPException(422, "Contenu non textuel refusé.")
        textes.append(objet[cle])
        poses.append((objet, cle))

    propres = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in {"system", "developer", "user", "assistant", "tool"}:
            raise HTTPException(422, "Message ou rôle non pris en charge.")
        neuf = {"role": m["role"]}
        contenu = m.get("content")
        if isinstance(contenu, list):
            if any(not isinstance(p, dict) or p.get("type") != "text" for p in contenu):
                raise HTTPException(422, "Images, sons et fichiers sont refusés : le Sas ne sait pas les masquer.")
            neuf["content"] = [{"type": "text", "text": p.get("text", "")} for p in contenu]
            for p in neuf["content"]:
                note(p, "text")
        elif contenu is not None:
            neuf["content"] = contenu
            note(neuf, "content")
        else:
            neuf["content"] = None
        if m.get("tool_call_id"):
            neuf["tool_call_id"] = m["tool_call_id"]
        if m.get("tool_calls"):
            neuf["tool_calls"] = []
            for a in m["tool_calls"]:
                f = {"name": a["function"]["name"], "arguments": a["function"].get("arguments", "{}")}
                neuf["tool_calls"].append({"id": a.get("id"), "type": "function", "function": f})
                note(f, "arguments")
        propres.append(neuf)

    def descriptions(o):
        """Parcourt les outils pour collecter les descriptions à masquer."""
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "description" and isinstance(v, str):
                    note(o, k)
                else:
                    descriptions(v)
        elif isinstance(o, list):
            for v in o:
                descriptions(v)

    sortie = {k: v for k, v in corps.items() if k in CHAMPS}
    if corps.get("tools"):
        sortie["tools"] = json.loads(json.dumps(corps["tools"]))
        descriptions(sortie["tools"])

    coffre = Coffre(detecteur, termes)
    masques = coffre.masque(textes)
    for (objet, cle), masque in zip(poses, masques):
        objet[cle] = masque
    doutes = detecteur.doutes("\n".join(masques))
    # Les noms de champs et d'outils ne sont pas masqués : on contrôle donc la requête entière.
    coffre.controle([json.dumps([propres, sortie.get("tools")], ensure_ascii=False)])
    if propres[0]["role"] == "system" and isinstance(propres[0]["content"], str):
        propres[0]["content"] = CONSIGNE + "\n\n" + propres[0]["content"]
    else:
        propres.insert(0, {"role": "system", "content": CONSIGNE})
    sortie["messages"] = propres
    if MODELE:
        sortie["model"] = MODELE
    return sortie, coffre, doutes


def bilan(coffre: Coffre) -> dict:
    """Compte les jetons produits par type, sans jamais exposer les valeurs."""
    return dict(Counter(re.sub(r"_\d.*", "", j[1:-1]) for j in coffre.valeur_de))


# --- LLM simulé : sert à la démo sans réseau, clairement signalé comme tel ---

def reponse_simulee(requete: dict) -> str:
    """Fabrique une réponse simulée qui cite les jetons reçus, pour la démonstration hors ligne."""
    texte = "\n".join(m["content"] for m in requete["messages"] if m["role"] == "user" and isinstance(m["content"], str))
    jetons = list(dict.fromkeys(re.findall(r"\[[A-Z_]+_\d+(?:_[A-Z0-9]+)*\]", texte)))
    pers = [j for j in jetons if re.fullmatch(r"\[PERSONNE_\d+\]", j)]
    autres = [j for j in jetons if not j.startswith("[PERSONNE")]
    lignes = ["Bonjour,", ""]
    if pers:
        lignes.append(f"Synthèse du dossier de {pers[0]}.")
        if len(pers) > 1:
            lignes.append(f"Autres personnes citées : {', '.join(pers[1:])}.")
    else:
        lignes.append("Synthèse du document.")
    if autres:
        lignes += ["", "Éléments à vérifier avant envoi :"] + [f"- {j}" for j in autres]
    return "\n".join(lignes + ["", "Bien à vous"])


def _bloc_simule(contenu: str) -> dict:
    """Met une réponse simulée au format d'un bloc ``chat.completion``."""
    return {"id": "simule", "object": "chat.completion", "created": int(time.time()), "model": "llm-simule",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": contenu}, "finish_reason": "stop"}]}


async def appelle(requete: dict) -> dict:
    """Envoie une requête masquée au LLM configuré, ou renvoie une réponse simulée."""
    if not AMONT:
        return _bloc_simule(reponse_simulee(requete))
    try:
        r = await http.post(f"{AMONT}/chat/completions", json=requete, headers=entetes())
    except httpx.HTTPError as e:
        raise HTTPException(502, f"LLM injoignable ({type(e).__name__}).")
    if r.status_code >= 400:
        raise HTTPException(502, f"Le LLM a répondu par une erreur {r.status_code}.")
    return r.json()


def entetes() -> dict:
    """Construit les en-têtes d'authentification vers le LLM amont."""
    return {"Authorization": f"Bearer {CLE_AMONT}"} if CLE_AMONT else {}


def restaure_message(coffre: Coffre, message: dict):
    """Restaure le contenu textuel et les arguments d'outils d'un message du LLM."""
    for k in ("content", "refusal", "reasoning_content"):
        if isinstance(message.get(k), str):
            message[k] = coffre.restaure(message[k])
    for a in message.get("tool_calls") or []:
        a["function"]["arguments"] = coffre.restaure(a["function"].get("arguments") or "", json_=True)


async def flux(requete: dict, coffre: Coffre):
    """Relaie la réponse au fil de l'eau en restaurant les jetons.

    Un tampon par choix et par canal conserve les jetons coupés entre deux
    morceaux du flux jusqu'à leur fermeture.
    """
    tampons: dict[tuple, RestaurationFlux] = {}

    def passe(cle, morceau, json_=False):
        """Pousse un morceau dans le tampon de restauration correspondant."""
        return tampons.setdefault(cle, RestaurationFlux(coffre, json_)).ajoute(morceau)

    def evenement(o):
        """Formate un objet en événement ``data:`` de type SSE."""
        return f"data: {json.dumps(o, ensure_ascii=False)}\n\n"

    def vide(i, modele):
        """Libère ce qui restait en attente pour le choix i."""
        delta = {}
        for cle in [c for c in tampons if c[0] == i]:
            reste = tampons.pop(cle).termine()
            if reste and cle[1] == "outil":
                delta.setdefault("tool_calls", []).append({"index": cle[2], "function": {"arguments": reste}})
            elif reste:
                delta[cle[1]] = reste
        return evenement({**modele, "choices": [{"index": i, "delta": delta, "finish_reason": None}]}) if delta else ""

    async def lignes():
        """Produit les lignes de données du flux, simulées ou relayées depuis l'amont."""
        if not AMONT:
            texte = reponse_simulee(requete)
            for i in range(0, len(texte), 7):
                yield json.dumps({"id": "simule", "object": "chat.completion.chunk", "model": "llm-simule",
                                  "choices": [{"index": 0, "delta": {"content": texte[i:i + 7]}, "finish_reason": None}]})
            yield json.dumps({"id": "simule", "object": "chat.completion.chunk", "model": "llm-simule",
                              "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
            return
        async with http.stream("POST", f"{AMONT}/chat/completions", json=requete, headers=entetes()) as r:
            if r.status_code >= 400:
                yield json.dumps({"error": {"message": f"Le LLM a répondu par une erreur {r.status_code}."}})
                return
            async for l in r.aiter_lines():
                if l.startswith("data:") and l[5:].strip() != "[DONE]":
                    yield l[5:].strip()

    modele = {}
    try:
        async for l in lignes():
            o = json.loads(l)
            modele = {k: v for k, v in o.items() if k not in ("choices", "usage")}
            for c in o.get("choices") or []:
                i, d = c.get("index", 0), c.get("delta") or {}
                for k in ("content", "refusal", "reasoning_content"):
                    if isinstance(d.get(k), str):
                        d[k] = passe((i, k), d[k])
                for a in d.get("tool_calls") or []:
                    f = a.get("function") or {}
                    if isinstance(f.get("arguments"), str):
                        f["arguments"] = passe((i, "outil", a.get("index", 0)), f["arguments"], True)
                if c.get("finish_reason") and (fin := vide(i, modele)):
                    yield fin
            yield evenement(o)
        for i in {c[0] for c in tampons}:
            if fin := vide(i, modele):
                yield fin
    except (httpx.HTTPError, ValueError) as e:
        yield evenement({"error": {"message": f"Flux interrompu ({type(e).__name__})."}})
    yield "data: [DONE]\n\n"


async def masque_requete(corps: dict, termes: list[str] = ()):
    """Masque une requête hors de la boucle asynchrone et journalise uniquement des comptes."""
    debut = time.perf_counter()
    try:
        requete, coffre, doutes = await asyncio.to_thread(prepare, corps, termes)
    except FuiteDetectee as e:
        journal.warning("requête bloquée, types restants : %s", e)
        raise HTTPException(422, f"Requête bloquée : une donnée subsistait après masquage ({e}).")
    except (KeyError, TypeError, AttributeError):
        raise HTTPException(400, "Structure de message invalide.")
    ms = round((time.perf_counter() - debut) * 1000)
    journal.info("masquage %s ms, %s, %s mot(s) douteux", ms, bilan(coffre), len(doutes))  # des comptes, jamais de valeurs
    return requete, coffre, ms, doutes


@app.post("/v1/chat/completions")
async def completions(req: Request):
    """Route compatible OpenAI : masque la requête, interroge le LLM et restaure la réponse."""
    verifie_cle(req)
    corps = await lit_corps(req)
    termes, accepte = corps.pop("sas_masquer", None) or [], corps.pop("sas_accepter_doutes", False) is True
    if not isinstance(termes, list) or not all(isinstance(t, str) for t in termes):
        raise HTTPException(400, "« sas_masquer » doit être une liste de textes.")
    requete, coffre, _, doutes = await masque_requete(corps, termes)
    if STRICT and doutes and not accepte:
        raise HTTPException(422, {"message": "Mots à vérifier avant envoi. Ajoutez-les à « sas_masquer », ou "
                                             "passez « sas_accepter_doutes » à true.", "doutes": doutes})
    tetes = {"X-Sas-Doutes": str(len(doutes))}
    if requete.get("stream"):
        return StreamingResponse(flux(requete, coffre), media_type="text/event-stream", headers=tetes)
    rep = await appelle(requete)
    for c in rep.get("choices", []):
        restaure_message(coffre, c.get("message") or {})
    return JSONResponse(rep, headers=tetes)


@app.get("/sante")
def sante():
    """Indique l'état du Sas, le pack actif et si le LLM est configuré ou simulé."""
    return {"etat": "ok", "pack": detecteur.pack, "detection": detecteur.mode, "llm": "configuré" if AMONT else "simulé"}


if DEMO:
    @app.get("/")
    def page():
        """Sert la page de démonstration interactive du Sas."""
        return FileResponse(Path(__file__).parent / "static" / "demo.html")

    @app.post("/demo/passage")
    async def passage(req: Request):
        """Montre chaque étape du masquage et de la restauration.

        Cette route expose les données intermédiaires : elle est réservée à la démonstration.
        """
        verifie_cle(req)
        corps = await lit_corps(req)
        texte, consigne = str(corps.get("texte", "")), str(corps.get("consigne", ""))
        requete, coffre, ms, doutes = await masque_requete(
            {"model": MODELE or "demo", "messages": [{"role": "user", "content": f"{consigne}\n---\n{texte}"}]},
            [str(t) for t in corps.get("masquer") or []])
        commun = {"envoye": requete["messages"][-1]["content"], "ms": ms, "table": coffre.valeur_de, "bilan": bilan(coffre),
                  "doutes": doutes, "llm": "LLM connecté" if AMONT else "LLM simulé"}
        if doutes and corps.get("accepter") is not True:
            return {**commun, "retenu": True}  # rien n'est parti
        rep = await appelle(requete)
        brut = rep["choices"][0]["message"].get("content") or ""
        return {**commun, "retenu": False, "brut": brut, "restaure": coffre.restaure(brut)}
