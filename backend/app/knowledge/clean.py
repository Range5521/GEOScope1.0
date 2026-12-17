import re
from functools import lru_cache
from difflib import SequenceMatcher
import tiktoken
from ..monitoring.catalog import digest
from .parse import units, ParseError


@lru_cache
def tokenizer():
    return tiktoken.get_encoding("cl100k_base")


def size(text):
    return len(tokenizer().encode_ordinary(text))


def pieces(line):
    # Split large paragraphs on punctuation or character boundaries, never in a UTF-8 sequence.
    start=0
    while start<len(line):
        end=min(len(line),start+3500)
        while size(line[start:end])>1010:
            end=start+int((end-start)*.82)
        if end<len(line):
            sep=max(line.rfind(p,start+(end-start)//2,end) for p in "。！？；. ")
            if sep>=0:
                end=sep+1
        yield start,line[start:end]
        if end==len(line):
            return
        floor=start+1
        start=end
        while start-16>=floor and size(line[start-16:end])<=120:
            start-=16


def clean(raw,filename,web=False):
    warnings=[]
    blocks=[]
    hashes={}
    duplicates=0
    section=None
    lines=[]
    total=0

    def flush():
        nonlocal duplicates
        if not lines:
            return
        text="\n".join(v[0] for v in lines)
        sha=digest(text)
        key=(section,sha)
        locations=[]
        offset=0
        for value,loc,start in lines:
            locations.append(dict(label=loc,start=offset,end=offset+len(value),source_offset=start))
            offset+=len(value)+1
        if key in hashes:
            hashes[key]["locations"].extend(locations)
            duplicates+=1
            return
        flags=[]
        if re.search(r"(?<!\d)1[3-9]\d{9}(?!\d)|[\w.-]+@[\w.-]+\.\w+",text):
            flags.append("疑似联系方式")
        if len(text)>45 and any(.8<len(v["body"])/len(text)<1.2 and
              SequenceMatcher(None,v["body"][:600],text[:600]).ratio()>.91 for v in blocks[-4:]):
            flags.append("近似重复，保留待核对")
        block=dict(section=(section or "")[:500],body=text,sha256=sha,tokens=size(text),
                   locations=locations,flags=flags)
        blocks.append(block)
        hashes[key]=block
        if len(blocks)>3000:
            raise ParseError("文本块超过 3000，请拆分资料")

    length=0
    previous=None
    for title,loc,original,table in units(raw,filename,web,warnings):
        line=re.sub(r"[\x00-\x1f\x7f\u200b\ufeff\s]+"," ",original).strip()
        if not line:
            continue
        total+=len(line)
        if total>3000000:
            raise ParseError("正文超过 300 万字符，请拆分")
        if table and size(line)>1200:
            raise ParseError(f"{loc} 内容过长，请拆分该行")
        if title!=section:
            flush()
            section,lines,length,previous=title,[],0,None
        if line==previous and not table and len(line)>=16:
            # Merge source references without dropping evidence.
            lines[-1]=(lines[-1][0],lines[-1][1]+" / "+loc,lines[-1][2])
            duplicates+=1
            continue
        previous=line if len(line)<300 else None
        for start,value in ([(0,line)] if table else pieces(line)):
            count=size(value)+1
            if lines and (length+count>1180 or start):
                flush()
                tail=[]
                length=0
                if not table and not start:
                    for old in reversed(lines):
                        n=size(old[0])+1
                        if length+n>min(130,1180-count):
                            break
                        tail.insert(0,old)
                        length+=n
                lines=tail
            lines.append((value,loc,start))
            length+=count
    flush()
    if not blocks:
        raise ParseError("无可提取正文，扫描件请先 OCR，动态网页请改用粘贴文本")
    return blocks,dict(warnings=warnings[:20],duplicates=duplicates,characters=total,
                       tokens=sum(v["tokens"] for v in blocks))
