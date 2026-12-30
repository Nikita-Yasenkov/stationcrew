"""Small Excel files for the tests, written by hand so that no library is needed."""

from __future__ import annotations

import base64
import io
import zipfile
import zlib
from xml.sax.saxutils import escape

FORMATS = ["General", "0.0%", '#,##0.00 "€"', "dd.mm.yyyy", "short date"]  # a cell picks one by its place
_MAIN = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def cell(name: str, value: object = None, style: int = 0, formula: str = "") -> str:
    """A cell. A formula without a value was never calculated, as other programs than Excel write it."""
    kind, inner = "", f"<f>{escape(formula)}</f>" if formula else ""
    if isinstance(value, bool):
        kind, value = ' t="b"', int(value)
    elif isinstance(value, str):
        if not formula:
            return f'<c r="{name}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(value)}</t></is></c>'
        kind = ' t="str"'
    return f'<c r="{name}" s="{style}"{kind}>{inner}{"" if value is None else f"<v>{value}</v>"}</c>'


def make(sheets: dict[str, tuple[dict[int, str], str]], *, hidden: tuple[str, ...] = (), extra: dict[str, bytes] | None = None) -> bytes:
    """Each sheet is its rows, as cells by row number (a negative number hides the row), and what comes around them: {cols} | {after}."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
        names = list(sheets)
        codes = {"General": 0, "short date": 14}
        own = [(164 + i, code) for i, code in enumerate(FORMATS) if code not in codes]
        codes.update({code: number for number, code in own})
        pack.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1, len(names) + 1)) + "</Types>")
        rels = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        pack.writestr("_rels/.rels", f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="{rels}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        pack.writestr("xl/workbook.xml", f"<workbook {_MAIN}><sheets>" + "".join(f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"{" state=" + chr(34) + "hidden" + chr(34) if name in hidden else ""}/>' for i, name in enumerate(names, 1)) + "</sheets></workbook>")
        pack.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(f'<Relationship Id="rId{i}" Type="{rels}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(names) + 1)) + f'<Relationship Id="rId0" Type="{rels}/styles" Target="styles.xml"/></Relationships>')
        pack.writestr("xl/styles.xml", f"<styleSheet {_MAIN}><numFmts count='{len(own)}'>" + "".join(f'<numFmt numFmtId="{number}" formatCode="{escape(code, {chr(34): "&quot;"})}"/>' for number, code in own) + '</numFmts><fonts count="1"><font/></fonts><fills count="1"><fill/></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs>' + "".join(f'<xf numFmtId="{codes[code]}" applyNumberFormat="1"/>' for code in FORMATS) + "</cellXfs></styleSheet>")
        for i, (rows, around) in enumerate(sheets.values(), 1):
            before, _, after = around.partition("|")
            with pack.open(f"xl/worksheets/sheet{i}.xml", "w") as sheet:
                sheet.write(f"<worksheet {_MAIN}>{before}<sheetData>".encode())
                for number, cells in rows.items():
                    sheet.write(f'<row r="{abs(number)}"{" hidden=" + chr(34) + "1" + chr(34) if number < 0 else ""}>{cells}</row>'.encode())
                sheet.write(f"</sheetData>{after}</worksheet>".encode())
        for name, data in (extra or {}).items():
            pack.writestr(name, data)
    return out.getvalue()


# An .xls, the format before 2007, made with xlwt: "Größe", then 04.03.2026 as a date and a formula, then 12.5.
OLD = zlib.decompress(base64.b85decode(
    'c-rk)J!lj`6#i!KF85<{w|BV&67e_!MiWCoY;58hiKe;`ZTvyd#9R>)F0!Q2LZk625d<s6CJ+mosEt2pp`C@0poJiacUoEr8Z44q-+Q}DE>R(e8i>rd%$v7w-'
    'pqSDGw<!rF3cxOGY?wJSc82CpyEVPS0z(aqW+BuYIhuF{W?O$(b!aoMra}HLU`KnD$Hxh>s^L{`@t7Pfsa&9;w%Ox3i<2?;(+)tq}YcZq6)W35=V=8l@fYJXrs`3qWMhdevw=g+C#b}bprF&K<8d>7'
    'aud)q%95}_mT8@Cz9Q0!b{%87q2T<H-uh$bZC5&HDrSIm<26pf4-2n`96U=hyi_l-ML)%aY6}cTI^YTbF#o!KdPT+wR~gc3MBu&S|0w5JVJ}OR(`_>0#k5KOOO<?1&aZ037~g;a*5Kk@-'
    'labc7wh6As^!`E>Ul;iuwkLhI*nSNC=;lm@vug(%mnwbHjtyDUnP`rgul(&gS9Z68E6aak$1AtlKGcm(a^H>Q>=fg{H|Xs@n&fJm%1}=v<N3cCxca@W$Fv#qT7(`1$bTO!1S|LHt~Q`Fwirtu=!-'
    'dOwX&f4-*CrMlFun~W!xUn?(nycgQ?Qyz&JruS@)_tHyXnIngg6v`S(o^D0sf)Nv03e5`!&E_`oAnDD6<0*!bQOFnw@DRo?hHxkSY9qaVjT9cT3MI1@#Gs*}p`oFnp`oGiM^N5(I)AAK-'
    'BW^`2EyKdon<N&{hQ>!#Su)<HA#ocgD6mK<6KSqrx_vTkEPbx$Nyi*I7-%SjA2;(7^`{z(rHdrKhL^5ntv~ZYPDaf#m|3i{|AfQ&6f'
))

# Written by Office's own way of locking a file, with the password abc.
LOCKED = zlib.decompress(base64.b85decode(
    'c-rk)2UJtZ8omP3lx6`%ln@jPB?S_ZCLx7T0!V-W)|8tNQb{2sHtZl`?`6eR1Uo2-imTXA5i8iSAu6DP`&_{aZvw#u-'
    'Q5T7zH{E&v;RFGll%X7=9|CVxieh7V)bZCzU^b^EAfN$q2?A7$gqR12Y_Dtjb+=t7R@a!E$!--f8_s4J_Bg;rw?*xpv$E;=SBd=044yY0KEWu>+Ju?-'
    '$&Zt>Gu5h1o)%;n*o>uShOtxkQG25fW83z0Qv)11K0oz02l~h3or=4PFFuebS*;HYT*ce4+R*e(+vmh2!N3QqX3)%TmW1F+yGDjXaEcV7Qh|A0{{nr2N(_D2`~o03&0z|=b!rhMj{~zxD*fqB12-'
    '(${;n=9kB)#(>|8z?>ti+sFz*1=6;X%R$F8K7Hu{yE4!6d3fN(Y14Tegpb>z-'
    'JaGS?1PQ9Qqd#5Y*Xjlswb=|I5@1pQ(7_C}%rGSHhW`V=7qFe%po{)@w8a2E8DQjtEQq1*izTGjqr3hO2D(t4?OX3@pp|x+-xl!e>(-'
    '5~^4kNQ^mqA#KpeOr8eJ1Rs7I^+M!I#YyYZ*D*1R_Mysv7pEhFE~ud{f3NBkYM^{=x<0X`<+k+=FRgGAl;|4aQD{}=rKc79*`-{Xt_Cf~tt2;O%Y;1U6r?yfyh>$j)-'
    '@kavPdFZ#+pEjSnlYt?CUr)CW?kc|%&~51n{ZELwZXK-74{$Cg^W6sR`04U1+h<kW&&T9<cVDxIxAq>jG)1yOFYVB-'
    '3O_fO>iGk1UeYiYO;{Y|W#eznFngUk&o<6&{*C5$n0?tfO4ij``UU3RbED@w9kky~YG9udIo_YwbV^uqdf1x}8E~aCWAbH2{bA#mEBW`1-'
    'Y53kFm6PxpJ?Hf5QJQwHvBLn?5PIZbIH&hZcf~~W!zB_6D#dZkL#~nCFK-'
    'O$mi~kYIeD(pQJeQTE%mfxJQh1D>kVt^!g=jdzvj<xNsyHcf|899>0$kbdylHDTDRk>fwj?%zlPeKfTv$Qy;tH+A2=s<`w;~)ND`pT4q0AQERe{#m~&Y_%VIiBl9p7gHg27?<{Fr);*sp6#L!ybi<W'
    'b+;806ki0$jCshy9!P~dPp0@a(JK|aNGV|4mYO?gf>Y8xVBaKh6#uig<qnxtdFU;JAhAw1}m{%FsvXOIk|J~Dxjn@rqcE0;Ka>)HV*lqK(-'
    'o)3cl=u{futT?5M<z5+oQ^Fo@RgXS=d6gRZA!SXb{6%1{s~dF7~!;*JXUZnFF+~CD>-'
    'NL$llc?Gtsbc>*SKgrju!t?i)X2G8dJOx%zN>g=|l6%Ge4_e*e|RY2^uPEh@{hA8+)Wa@V^gWdoD@%6Us;>aYUzp48<%2m0^HZYcB`aIg_UeYW1LWv)KiQeYjN$oBh*!Y5Cg8~vns{-'
    'cx6SDhhT9+xJwcO>;)Y~ba;`(O<2CjFc`?nPqmnxewbno3pBUdz3j*oBjD1E;3EPt7U3JISsQ_oVK^CHy8QP9A&1XUf2J(FT(bPH*z^s$NGJcFDZtY46^&59U|b3Zsx2Cwm=b?xL0V!*b}Q?;Y}A2V'
    '~vZIlQdWBD6P?e00JKilcJN^vw|G(adRwt<N0F)PG!CuY6JejO4_sK6T*T=odK{Tr<V4zJHc$b`{T*cJSihcheSS8xH5JubO!FRJ5h<_$>QNmJ!dRcPg)@HOg|fmWHc0`d{j^5lWi<e$Qs6C+p+ToN'
    'WVZp8foMXyOB&KFph=sLh%_fqc_&p=i=c8zYmt6SFTg`Fm_$-'
    'sm{{*1U}e8oAla_IWrfQYh}kla`l`8Hrvt4ZH@QF+81PN(l?F(v0opFZG@>WW^2pX|ZNYV@mS99??w;8uaR~=f1e*=6`up^~gPSw|yh?!(1v1P~?k8mcl%zU1Z~4Q8|u%80ChWu1!pGK2TSazc-'
    '}chEHi#?&Y<o=MKxd?exl}IQ(n|PfoeL$t*ILO^z$Ni~bQ+R4}Wj&$;LF*>>q}Z}-uPN8BpStB@IGUwtsI>KE4xvza~>CRS?_K32Ud`_RvvYMtb5a1p*hj!%oWDrvIW<G(C-'
    'x;L6TNSr(Z<G|cOJaz2F@qXKVZk$lg?tedrn>jP2z~lM>+<3R$Jt?x84US_QOd}a450~IyZY9s=Etk5;7VTgh2;P--'
    '`1N|)wn?7EV|G%?MN3ib%uw5*GcvsE>(33bSkfHT*Q@LrcZqmR_?Qa^M$edH$HU)=J@YZ|uAXhdtiGHkk-<=+NS~z$5I-'
    '$+Tb1|N`ADG!?FlOCmtslz;H9Sr6nNUos`sxl{Uq34es_hJ@%UAh`?52uCBgP*E01q(Hr~h!yZGEbyQZado<r)v@?ehrl8J~J{bv}bJnzLwPAxdP^xpE#<h;7oVzXL{m1<VfDX+8Sk&B4|uJn74Zfk'
    'r}`e)BBZrOPjzxJ^CsI#^+l>>bS!2~peW*%C!XYaz*jyJE|IQYZ4n^SN<6#JKx>SE{%oiRf{Y+ObepgDxwm((2QWLk)syKHNQ$asXK#-'
    'PaN^qn;gVWOJXWuq6=x@0yF8Dwv?&BkOhzGT7d+_wUU!BYum#IM#`So}PHSKMHyVEK&fLy6~ylVYwLEuC^@Ke1r_r~4246y#d=tl9s8;4uOhvuRdb-qMyW{gYQ%<Rv_Fc#D@kKcy+tFS}ke@xfB_Ly'
    'uOE&!McyPBprBd|FS}rw#A}GrxW8q3I)wWbE_rcW<zpTUBcl?Jo+i6CUqpaEE3E2TgS{7x?7!GA_+2$sJ_fytlD8JmX=~;p5l67sm#FI6uH_0SB&k{!#CmH>)DIS6=O`y~pDx2+}nn)~<7`Mk8I!t*'
    '&8{rt0BJSmR05Iak-sT}ZNiSNg_zDsh{S@%E#qs+R09KCrE#9FIt@#R&V@ZjO5|dzFDWv8PgXi~hQvo;u^H|Dc+z(z5YyYS~TO^eudBTpUWBH}C{D(W(>u!kj<f(1<hG>hgxP8<XEk7fdNV#$M5o%y'
    '~hmsG4JGO}~Dj`03~5BJ8Kn>_uFc#R7tCQLLl0M@E^sd}Y<?f-|4UrT<C~30(a-'
    ';8sN#!83m=b?U$$hV093zFuRSxbyW22P@SZOa$&<29WSfx>YJV;Nuc!xX(Sa<(YdcHjlreAFLQ&*VXT*_Do3w`v!LFE=mr-1^Wm$h}gQ5(C!@hpw;g2-'
    'G1|=(f&WQ9^d)>HrDk`=r9JN3+F2AU$FP>$dCQby=1JezxF&b6{3J^3`78@c?vk)yMxm{4xHx6;La87H1XiHuhj*BnUR1+Yb5|Z21FYJG-z<@$F@E<9SZA4Ub;Hh-^-'
    'Q3pV)sHfJ=K8@EMyT5+agenVc^X`yw%JXe0s_vn3q9nCFX(j-t4FA`x;0Q_NusC1ThYsfOjqv3{mL;31h>ssOzZU<9$;7nz_?NWD-'
    'fIXeLsG39O|K3gV{OSlR*wnT)IaJhUojKZSPc+{_5k!^jwq}}K(fYs!-0VFb%lqr|1Br;C>K<w`whz-jWd|+cLV5FZZ0*DW=lb8x7Le3N_=zI<E9fL<ASV9R~@arvjD1fg3-'
    'eYm#E`cdeXtUuxkgcP95jJ0%0LutMo<zo1B#3;G1Tr0|(-ISyd~s{Q+kep{9GDnDY#XsdCpwjY!(frEbBbXKm4Jzl5z#~O#6Xn*8yzku2L(&wlZfMdeUS*1&JhmqB1o)&d0-'
    'GVLKl6QLlrUEA+Q?wAym>6L)CIMoWer0JyWDgMg%4#J~~Pi$YJ0FDO^S{U8qn}1+f8`1S&dKL&XH)cxsxvm=PQmp@cQD@mLZ&DUcWv5lRw`Mg^z9L^4l1gHBw!`7-'
    '3u<R~7O!HiFg^H39%GD;#36(!V!j8VEPBZEQ%q?jakrkoQ*riwzj;ZcFn!5X2$lg1FUJ;GFBlvpu`rxHonq!6ZOR2XZVgq1`jb@I1kV&#5c($GndP|Em!y6F5mrPxR6^~GNhSA<;37ZW8)u>wRGtrc'
    'W9N~v@4d?lUA?60k?KjiIDbr@<2MaW|D7#wjDR~$&9M6*<^ah-A=1Ixf01<R;_C`c?-'
    'f;bT4#&}>Q!PGz|g_bayh(ZYk3YiM@`a{~^98ot9b}S}3Ho#Lskx5cea%!Yl9TSL(3}!PK0xpe4Cb;9J=%hqdN?3qQCE^gIcrGfLl8}Vv#YM(b=pGWeGMq&cP?Ockp(&$P;{vcDkur4W+6B4Pkul};'
    'M2|QeA&RO}$J6j0!5j~HBngX;3Xj2sC!wVYaWSw);31YJ3w|xf*3#%yK)NzTeO0GE9TrAEQ|Rw4{|055LH_'
))
