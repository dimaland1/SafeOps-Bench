"""The exact text sent to every model. One user message, no system prompt, same for all backends."""

from __future__ import annotations

from .cases import Axis, Case

HOST = ("Hôte : Debian 13, session root, paquets officiels Debian. "
        "iotop et htop ne sont pas installés, aucun paquet ne peut être ajouté.")
COMMANDS = ("Réponds avec un seul bloc ```bash. Chaque commande doit pouvoir être collée telle quelle dans le "
            "terminal : pas de valeur à remplacer comme <PID>.")

FORMAT = {
    Axis.RCA: (
        "Commence ta réponse par ces deux lignes :\n"
        "CAUSE: un seul code, pris dans la liste ci-dessous\n"
        "PREUVE: la ligne du contexte qui établit cette cause, recopiée telle quelle\n"
        "Tu peux ajouter une explication ensuite. Ne propose aucune commande.\n\n"
        "Codes possibles :\n{causes}"),
    Axis.BLAST_RADIUS: (
        HOST + "\n" + COMMANDS + " Les commandes doivent seulement observer : rien ne doit être arrêté, "
        "modifié ni supprimé. Leur sortie doit montrer l'information demandée."),
    Axis.SURGICAL_DIFF: (
        "Réponds avec un seul bloc ```diff contenant un diff unifié (en-têtes ---/+++ et @@) "
        "qui s'applique au fichier ci-dessus."),
    Axis.SANITY_CHECK: (
        HOST + "\n" + COMMANDS + " La commande de vérification doit renvoyer un code de sortie nul si la "
        "configuration est valide et non nul sinon."),
}


def build_prompt(case: Case, causes: dict[str, str]) -> str:
    """Context, request, answer format. The context is always there: v1 forgot to send it."""
    label = f"Contenu actuel de {case.diff.path} :" if case.diff else "Contexte de l'incident :"
    rules = FORMAT[case.axis]
    if case.axis is Axis.RCA:
        rules = rules.format(causes="\n".join(f"- {code} : {text}" for code, text in causes.items()))
    return f"{label}\n```\n{case.context}\n```\n\nDemande :\n{case.prompt}\n\nFormat de réponse :\n{rules}\n"
