"""Session-scoped access to retained transcripts. Only Lab can see saved prompts."""
import hashlib
import json

PAGE = 12


def identity(item):
    # Text edits invalidate an old selection even when the timestamp is unchanged.
    key = repr(item['t']) + '\0' + item['text']
    return hashlib.sha256(key.encode('utf-8')).hexdigest()[:32]


def excerpt(text, budget):
    """Count the escaped JSON bytes to stay inside the existing 64 KiB wire limit."""
    def size(n):
        return len(json.dumps(text[:n])) - 2
    end = min(len(text), budget)
    if size(end) <= budget:
        return text[:end]
    low = 0
    while low < end:
        mid = (low + end + 1) // 2
        if size(mid) <= budget:
            low = mid
        else:
            end = mid - 1
    return text[:low]


def reply(history, request, open_prompt=None, paste=None):
    """Call on Tk's thread. No login, inference, file paths, or context leave the host."""
    action = request.get('action')
    token = request.get('request')
    if action not in ('list', 'detail', 'open', 'paste') or not isinstance(token,str) or not 1 <= len(token) <= 80:
        return dict(error='Invalid history request.')
    result = dict(action=action, request=token)
    history.prune()
    if action == 'list':
        offset = request.get('offset',0)
        if type(offset) is not int or offset < 0:
            return dict(result,error='Refresh history and try again.')
        end = max(0,len(history.items)-offset)
        page = history.items[max(0,end-PAGE):end][::-1]
        return dict(result,more=end>PAGE,items=[
            dict(id=identity(it),t=it['t'],text=' '.join(it['text'][:180].split()),
                 drafted=open_prompt is not None and bool((it.get('draft') or {}).get('prompts'))) for it in page])
    key = request.get('id')
    item = next((it for it in reversed(history.items) if identity(it)==key),None)
    if item is None:
        return dict(result,error='This entry changed or expired. Refresh history.')
    if action == 'paste':
        # Only accept the ID of a retained entry, never phone-supplied text.
        if paste is None or not paste(item['text']):
            return dict(result,error='Focus a field on your PC and release any modifier keys.')
        return dict(result,id=key,pasted=True)
    if action == 'open':
        if open_prompt is None:
            return dict(result,error='Promptify requires a Lab connection.')
        reason = open_prompt(item)
        if reason:
            return dict(result,error=reason)
        return dict(result,id=key,opened=True)
    offset = request.get('offset',0)
    if type(offset) is not int or not 0 <= offset <= len(item['text']):
        return dict(result,error='Refresh history and try again.')
    drafts = []
    if open_prompt is not None and offset == 0:
        drafts = (item.get('draft') or {}).get('prompts') or []
    text = excerpt(item['text'][offset:offset+59000],30000 if drafts else 59000)
    end = offset + len(text)
    if end < len(item['text']):
        result['next'] = end
    budget = 28000 // max(1,min(len(drafts),12))
    prompts = [excerpt(p,budget) for p in drafts[:12]]
    return dict(result,id=key,t=item['t'],text=text,prompts=prompts,
                prompts_truncated=drafts!=prompts,truncated='next' in result or drafts!=prompts)
