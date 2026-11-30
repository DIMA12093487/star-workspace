"""Typed OOXML authoring for the built-in, unapproved contract draft.
No editing/import of arbitrary Word XML or external templates. No signatures.
"""
import io
import zipfile
import xml.etree.ElementTree as ET

W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
R='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
ET.register_namespace('w',W);ET.register_namespace('r',R)
def node(name,parent=None,**attrs):
    item=ET.Element('{'+W+'}'+name,{'{'+W+'}'+k:str(v) for k,v in attrs.items()})
    if parent is not None:parent.append(item)
    return item
def paragraph(parent,text,bold=False,size=22):
    p=node('p',parent);pr=node('pPr',p);node('spacing',pr,after=120,line=276,lineRule='auto')
    run=node('r',p);rp=node('rPr',run);node('rFonts',rp,ascii='Arial',hAnsi='Arial',cs='Arial');node('sz',rp,val=size)
    if bold:node('b',rp)
    t=node('t',run);t.set('{http://www.w3.org/XML/1998/namespace}space','preserve');t.text=str(text)
    return p
def xml(element):return ET.tostring(element,encoding='utf-8',xml_declaration=True)
def render(values,number):
    root=node('document');body=node('body',root)
    paragraph(body,'ПРОЕКТ / НЕ СОГЛАСОВАН',True,26)
    paragraph(body,'ДОГОВОР ОКАЗАНИЯ УСЛУГ № '+number,True,26)
    paragraph(body,'Дата формирования: '+values['document.date'])
    paragraph(body,'Этот проект сформирован из данных CRM. До подписания сторонам необходимо согласовать содержание задания, сроки, порядок оплаты и приёмки, ответственность и условия прекращения договора. Само создание файла не подтверждает заключение договора или оплату.')
    paragraph(body,'1. Стороны',True)
    paragraph(body,values['issuer.legal_name']+', в лице '+values['issuer.signatory']+', далее «Исполнитель», и '+values['customer.legal_name']+', в лице '+values['customer.signatory']+', далее «Заказчик», подготовили настоящий проект для согласования.')
    paragraph(body,'2. Задание и стоимость',True)
    paragraph(body,'Наименование услуг из сделки: '+values['deal.title'])
    paragraph(body,'Стоимость задания: '+values['deal.amount'])
    paragraph(body,'Дата создания сделки в CRM: '+values['deal.created_at']+'. Она не подменяет дату подписания договора.')
    paragraph(body,'Конкретный состав результата, срок исполнения и условия приёмки стороны указывают в согласованном задании. Указанная стоимость не является подтверждением получения денег.')
    paragraph(body,'3. Условия, требующие согласования',True)
    for text in ['Срок начала и окончания оказания услуг: согласовать сторонам.','Порядок, срок и этапы оплаты: согласовать сторонам.','Форма передачи результата и срок рассмотрения замечаний: согласовать сторонам.','Ответственность сторон, конфиденциальность и порядок прекращения договора: согласовать сторонам.']:
        paragraph(body,text)
    paragraph(body,'4. Реквизиты сторон',True)
    table=node('tbl',body);props=node('tblPr',table);node('tblW',props,w=9000,type='dxa');borders=node('tblBorders',props)
    for side in ('top','left','bottom','right','insideH','insideV'):node(side,borders,val='single',sz=4,color='CBD5E1')
    grid=node('tblGrid',table);node('gridCol',grid,w=4500);node('gridCol',grid,w=4500)
    for a,b in [('Исполнитель','Заказчик'),('issuer.legal_name','customer.legal_name'),('issuer.tax_id','customer.tax_id'),('issuer.legal_address','customer.legal_address'),('issuer.bank_details','customer.bank_details'),('issuer.signatory','customer.signatory')]:
        tr=node('tr',table)
        for key in (a,b):
            tc=node('tc',tr);tcp=node('tcPr',tc);node('tcW',tcp,w=4500,type='dxa');paragraph(tc,values.get(key,key),a=='Исполнитель')
    paragraph(body,'Подписи сторон отсутствуют. Подписание возможно только после согласования проекта.')
    section=node('sectPr',body);node('headerReference',section,type='default').set('{'+R+'}id','rIdHeader')
    node('pgSz',section,w=11906,h=16838);node('pgMar',section,top=1134,right=1134,bottom=1134,left=1134,header=567,footer=567,gutter=0)
    header=node('hdr');paragraph(header,'ПРОЕКТ / НЕ СОГЛАСОВАН · '+number,False,18)
    rels=b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    document_rels=b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rIdHeader" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="header1.xml"/></Relationships>'
    types=b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/></Types>'
    output=io.BytesIO()
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as package:
        for name,data in {'[Content_Types].xml':types,'_rels/.rels':rels,'word/document.xml':xml(root),'word/header1.xml':xml(header),'word/_rels/document.xml.rels':document_rels}.items():package.writestr(name,data)
    return output.getvalue()
