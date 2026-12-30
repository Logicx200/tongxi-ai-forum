"""公开回复适配：不尝试还原内部推理。仅保存计数字段和规范化的停止原因。"""
import json
import re


def count(v):
    return v if type(v) is int and 0 <= v <= 10**12 else None


def obj(v):
    return v if isinstance(v,dict) else {}


def first(d, *keys):
    for key in keys:
        v=count(d.get(key))
        if v is not None:
            return v
    return None


def metadata(data):
    raw=obj(data)
    u=obj(raw.get('usage'))
    g=obj(raw.get('usageMetadata')) or obj(u.get('usageMetadata'))
    choices=raw.get('choices') or raw.get('candidates')
    ch=obj(choices[0]) if isinstance(choices,list) and choices else {}
    reason=ch.get('finish_reason') or ch.get('finishReason') or raw.get('finish_reason')
    reason=reason.strip().lower() if isinstance(reason,str) else ''
    if reason in ('length','max_tokens','max_output_tokens','max_completion_tokens','max_tokens_exceeded'):
        finish='length'
    elif reason in ('stop','end_turn','completed'):finish='stop'
    elif reason in ('safety','content_filter','blocked','recitation','prohibited_content','blocklist','spii'):finish='filtered'
    elif reason in ('tool_calls','function_call'):finish='tools'
    elif reason in ('error','failed'):finish='error'
    else:finish='unknown'
    prompt=first(u,'prompt_tokens','input_tokens')
    if prompt is None:prompt=first(g,'promptTokenCount')
    output=first(u,'completion_tokens','output_tokens')
    thought=first(obj(u.get('completion_tokens_details')),'reasoning_tokens')
    if thought is None:thought=first(obj(u.get('output_tokens_details')),'reasoning_tokens')
    if thought is None:thought=first(u,'reasoning_tokens','thoughts_tokens','total_thought_tokens')
    if thought is None:thought=first(g,'thoughtsTokenCount')
    # OpenAI 格式的推理明细通常是 completion_tokens 的子集，不能重复加算。
    # Google usageMetadata 则将 candidatesTokenCount、thoughtsTokenCount 分开报告。
    candidates=first(g,'candidatesTokenCount')
    if output is None and candidates is not None:
        output=candidates+(first(g,'thoughtsTokenCount') or 0)
    total=max(first(u,'total_tokens') or 0,first(g,'totalTokenCount') or 0,
              prompt+output if prompt is not None and output is not None else 0) or None
    return {'finish':finish,'input_tokens':prompt,'output_tokens':output,'thought_tokens':thought,'reported':total}


def content_string(content):
    if isinstance(content,str):return content
    if not isinstance(content,list):return ''
    parts=[]
    for item in content:
        if not isinstance(item,dict) or item.get('type') not in ('text','output_text') or item.get('thought'):
            continue
        if isinstance(item.get('text'),str):parts.append(item['text'])
    return ''.join(parts)


def recover_object(text, allow_fragment):
    """只读顶层已出现的公开字段。可接收截断前的文字前缀，不拼写任何缺失的发言。"""
    decoder=json.JSONDecoder()
    def space(i):
        while i<len(text) and text[i] in ' \n\t\r':i+=1
        return i
    pos=space(1);result={}
    while pos<len(text):
        try:
            key,pos=decoder.raw_decode(text,pos)
        except (ValueError,RecursionError):break
        pos=space(pos)
        if not isinstance(key,str) or pos>=len(text) or text[pos]!=':':break
        pos=space(pos+1)
        try:
            value,end=decoder.raw_decode(text,pos)
        except (ValueError,RecursionError) as e:
            if (allow_fragment and key=='text' and text[pos:pos+1]=='"' and isinstance(e,json.JSONDecodeError)
                    and (e.msg.startswith('Unterminated string') or e.pos>=len(text)-5)):
                fragment=text[pos:]
                # 去掉末尾不完整的转义；只为 JSON 解码补一个结束引号，不补写内容。
                fragment=re.sub(r'(?<!\\)\\u[\da-fA-F]{0,3}$','',fragment)
                if (len(fragment)-len(fragment.rstrip('\\')))%2:fragment=fragment[:-1]
                try:result['text']=json.loads(fragment+'"')
                except ValueError:pass
            break
        if key in ('text','summary','nickname','reply_to'):
            if key in result:return None
            result[key]=value
        end=space(end)
        if end>=len(text) or text[end]!=',':break
        pos=space(end+1)
    return result if isinstance(result.get('text'),str) and result['text'].strip() else None


def output_plan(member):
    size=member['output']
    cap=size+member['headroom']
    # 正文目标是保守建议而非分词保证。优先让短请求给出正文而不是解释和元数据。
    words=min(220,max(8,(size-32)//3))
    if member['effort'] in ('high','xhigh') or 'gemini' in member['model'].lower():
        words=max(8,int(words*0.72))
    summary=0 if size<384 else min(64,words//3)
    return cap,words,summary


def diagnostics_text(info, cap):
    parts=[]
    labels={'length':'接口报告达到输出上限','stop':'接口报告正常结束','filtered':'接口报告内容被拦截',
            'tools':'接口报告工具调用','unknown':'接口未报告明确停止原因','error':'接口报告生成错误'}
    parts.append(labels[info['finish']])
    if info['output_tokens'] is not None:parts.append(f'输出 {info["output_tokens"]}（请求上限 {cap}）')
    if info['thought_tokens'] is not None:parts.append(f'推理 {info["thought_tokens"]} Token')
    if info['finish']=='length':parts.append('可降低推理强度，或在成员设置中手动增加额外生成余量')
    return '；'.join(parts)+'。'
