"""Read-only document extraction. Every unit includes its original location."""
import re
import struct
from collections import Counter
from io import BytesIO
from pathlib import Path
from bs4 import BeautifulSoup
from openpyxl.utils import get_column_letter


class ParseError(ValueError):
    pass


def legacy_doc(raw):
    # Word 97–2003 main story via the CLX piece table (MS-DOC).
    from olefile import OleFileIO
    with OleFileIO(BytesIO(raw)) as ole:
        stream = ole.openstream("WordDocument").read()
        flags = struct.unpack_from("<H", stream,10)[0]
        if flags & 0x100:
            raise ParseError("加密 DOC 请解密后重新上传")
        table = ole.openstream("1Table" if flags & 0x200 else "0Table").read()
    count = struct.unpack_from("<I",stream,76)[0]
    off,size = struct.unpack_from("<II",stream,418)
    clx = table[off:off+size]
    pos = 0
    while clx[pos]==1:
        pos += 3+struct.unpack_from("<H",clx,pos+1)[0]
    if clx[pos]!=2:
        raise ParseError("请将旧版 DOC 转为 DOCX")
    n = (struct.unpack_from("<I",clx,pos+1)[0]-4)//12
    if n<1 or n>100000 or count>3000000:
        raise ParseError("DOC 正文过长或格式不受支持")
    pos += 5
    parts = []
    for i in range(n):
        a,b = struct.unpack_from("<II",clx,pos+4*i)
        if a>=count:
            break
        fc = struct.unpack_from("<I",clx,pos+4*(n+1)+8*i+2)[0]
        length=min(b,count)-a
        if length<0:
            raise ParseError("DOC 段落索引异常")
        if fc & 0x40000000:
            start=(fc & 0x3fffffff)//2
            parts.append(stream[start:start+length].decode("cp1252",errors="replace"))
        else:
            parts.append(stream[fc:fc+length*2].decode("utf-16-le",errors="replace"))
    return "".join(parts).replace("\x07","\t")


def table_rows(rows, sheet):
    header = None
    for number,cells in enumerate(rows,1):
        if number>50000 or len(cells)>1024:
            raise ParseError("表格过大，请拆分后上传")
        values=[str(x).strip() if x is not None else "" for x in cells]
        if not any(values):
            continue
        if header is None:
            header=values
            header_row=number
            continue
        fields=[]
        for i,value in enumerate(values):
            if value:
                key=header[i] if i<len(header) and header[i] else get_column_letter(i+1)
                fields.append(f"{key}：{value}")
        yield sheet,f"{sheet} A{number}:{get_column_letter(len(values))}{number}（表头第 {header_row} 行）"," | ".join(fields),True
    if header and number==header_row:
        yield sheet,f"{sheet} 第 {header_row} 行"," | ".join(header),True


def pdf_units(raw,warnings):
    from pypdf import PdfReader
    pdf=PdfReader(BytesIO(raw))
    if pdf.is_encrypted:
        raise ParseError("加密 PDF 请解密后重新上传")
    if len(pdf.pages)>500:
        raise ParseError("PDF 超过 500 页，请拆分")
    pages=[]
    edges=Counter()
    total=0
    for page in pdf.pages:
        lines=[s.strip() for s in page.extract_text().splitlines() if s.strip()]
        total+=sum(map(len,lines))
        if total>3000000:
            raise ParseError("PDF 正文过长，请拆分")
        pages.append(lines)
        if len(lines)>3:
            edges.update(set((lines[0],lines[-1])))
    for p,lines in enumerate(pages,1):
        if not lines:
            warnings.append(f"第 {p} 页无文本层，可能需要 OCR")
        for i,line in enumerate(lines,1):
            if i in (1,len(lines)) and len(lines)>3 and (
                re.fullmatch(r"(?:第\s*)?\d+\s*(?:页|/\s*\d+)",line) or
                (len(line)<60 and edges[line]>=max(3,len(pages)*.7) and not re.search(r"\d|不|无",line))):
                continue
            yield f"第 {p} 页",f"第 {p} 页 · 行 {i}",line,False


def units(raw,filename,web,warnings):
    suffix=Path(filename or "").suffix.lower()
    if web:
        soup=BeautifulSoup(raw,"html.parser")
        for tag in soup.select("script,style,nav,footer,aside,header,noscript,svg,iframe,form,[hidden],[role=navigation],.do-not-print,.js-warning,.no-js-warning"):
            tag.decompose()
        root=soup.find("main") or soup.select_one('[role="main"],#main,#content') or soup.body or soup
        section=soup.title.get_text(strip=True) if soup.title else ""
        for i,table in enumerate(root.find_all("table"),1):
            rows=([cell.get_text(" ",strip=True) for cell in row.find_all(["td","th"])] for row in table.find_all("tr"))
            yield from table_rows(rows,f"网页表格 {i}")
            table.extract()
        for i,node in enumerate(root.find_all(string=True),1):
            if node.parent.name in ("h1","h2","h3"):
                section=node.parent.get_text(" ",strip=True)
            if type(node).__name__=="NavigableString" and node.strip():
                yield section,f"网页正文节点 {i}",str(node),False
    elif suffix==".pdf":
        yield from pdf_units(raw,warnings)
    elif suffix==".docx":
        from docx import Document
        from docx.table import Table
        section=""
        for i,block in enumerate(Document(BytesIO(raw)).iter_inner_content(),1):
            if isinstance(block,Table):
                yield from table_rows(([c.text for c in row.cells] for row in block.rows),f"Word 表格 {i}")
            else:
                if block.style and block.style.name.startswith(("Heading","标题")):
                    section=block.text
                yield section,f"正文块 {i}",block.text,False
    elif suffix==".xlsx":
        from openpyxl import load_workbook
        book=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        try:
            for ws in book.worksheets:
                if ws.sheet_state!="visible":
                    continue
                rows=([f"[公式] {c.value}" if c.data_type=="f" else c.value for c in row] for row in ws.rows)
                yield from table_rows(rows,ws.title)
        finally:
            book.close()
    elif suffix==".xls":
        import xlrd
        warnings.append("旧版 XLS 使用缓存值，需核对公式")
        book=xlrd.open_workbook(file_contents=raw,on_demand=True)
        try:
            for ws in book.sheets():
                if not ws.visibility:
                    yield from table_rows((ws.row_values(i) for i in range(ws.nrows)),ws.name)
        finally:
            book.release_resources()
    else:
        if suffix==".doc":
            warnings.append("旧版 DOC 仅解析正文，请核对格式和字符")
            text=legacy_doc(raw)
        else:
            text=raw.decode("utf-8-sig")
        section=""
        for n,line in enumerate(text.splitlines(),1):
            if suffix==".md" and re.match(r"^#{1,6}\s",line):
                section=line.lstrip("# ").strip()
            yield section,f"第 {n} 行",line,False
