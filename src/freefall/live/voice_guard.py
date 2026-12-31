"""Conservative fallback for utterances the action router declined."""

import re

from ..assistant import wake

PREFIX = re.compile(
    r"^(?:(?:hey |yo )?chat[, ]+|actually[, ]+|please |i (?:want|need) you to |"
    r"(?:can|could|would|will) you (?:please |also |mind )?|would you kindly |can we |let[’']s )+", re.I
)
FOREIGN = re.compile(r"^(?:abre|abrir|cierra|busca|ouvre|ferme|cherche|öffne|schließe|apri|chiudi)\b|^(?:打开|关闭|搜索|開いて)", re.I)
CLAIM = re.compile(
    r"\b(?:done|all set|on it|consider it done|here you go|i(?:'ve| have| just| already)? "
    r"(?:did|opened|closed|searched|played|started|clicked|typed|sent|saved|changed|copied|deleted|"
    r"downloaded|finished|completed|launched|set|ran|switched|paused|resumed|turned|moved|found)|"
    r"i(?:'ll| will|'m| am| can) (?:now |just |go ahead and )?(?:open|close|click|type|search|play|"
    r"do that|take care|launch|run|start|send|download|save|switch|turn|change|copy|move|pause|resume)\w*|"
    r"(?:is|was|has been|are) (?:now |successfully )?(?:open|closed|playing|paused|sent|saved|complete|done|ready)|"
    r"(?:opening|launching|closing|searching|playing|clicking|downloading|sending|saving) (?:it|that|your|the|now|youtube|github)|"
    r"(?:i'm|i am) (?:going to|about to) (?:open|close|search|click|play|send)|"
    r"he abierto|listo|c'est fait|erledigt)\b|已(?:经)?(?:打开|关闭|完成)", re.I
)


def missed_command(text):
    for part in re.split(r"[,;!?]|\b(?:and then|and|then|also|but actually)\b", text, flags=re.I):
        request = PREFIX.sub("", part.strip())
        if FOREIGN.match(request):
            return True
        if wake.COMMAND.match(request) and not re.match(r"^(?:explain|help|thanks|thank you|work out)\b", request, re.I):
            return True
    return False


def safe_chat(text):
    return bool(text.strip()) and not CLAIM.search(" ".join(text.replace("’", "'").split()))
