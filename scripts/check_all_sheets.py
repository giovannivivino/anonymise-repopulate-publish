"""Copy a workbook adding dashboards 'CHK 1..n' (6 worksheets each) so render can show EVERY sheet.
Usage: check_all_sheets.py book.twb tmp_copy.twb ; then twb_tool.py render tmp_copy.twb -d "CHK 1" ... --yes
Render the copy, never the delivered file; delete it afterwards."""
import re, sys, uuid, html
if len(sys.argv) < 3:
    sys.exit(__doc__)
src, dst = sys.argv[1:3]
s = open(src, encoding='utf-8', newline='').read()
names = [html.unescape(n) for n in re.findall(r"<worksheet name='([^']*)'>", s)]
G = 6
dashes, wins = [], []
for g in range(0, len(names), G):
    grp = names[g:g + G]; k = g // G + 1
    zones = []
    for i, n in enumerate(grp):
        x, y = (i % 3) * 33333, (i // 3) * 50000
        zones.append(f"          <zone h='50000' id='{i + 3}' name='{html.escape(n, quote=True).replace('&#x27;', '&apos;')}' w='33333' x='{x}' y='{y}' />")
    dashes.append(f"""    <dashboard name='CHK {k}'>
      <style />
      <size maxheight='800' maxwidth='1400' minheight='800' minwidth='1400' />
      <zones>
        <zone h='100000' id='2' type-v2='layout-basic' w='100000' x='0' y='0'>
{chr(10).join(zones)}
        </zone>
      </zones>
      <simple-id uuid='{{{str(uuid.uuid4()).upper()}}}' />
    </dashboard>""")
    vps = ''.join(f"        <viewpoint name='{html.escape(n, quote=True).replace('&#x27;', '&apos;')}' />\n" for n in grp)
    wins.append(f"""    <window class='dashboard' name='CHK {k}'>
      <viewpoints>
{vps}      </viewpoints>
      <active id='-1' />
      <simple-id uuid='{{{str(uuid.uuid4()).upper()}}}' />
    </window>""")
s = s.replace('\r\n', '\n')
s = s.replace('</dashboards>', '\n'.join(dashes) + '\n  </dashboards>', 1)
s = s.replace('</windows>', '\n'.join(wins) + '\n  </windows>', 1)
open(dst, 'w', encoding='utf-8', newline='').write(s.replace('\n', '\r\n'))
print(len(names), 'worksheets in', len(dashes), 'check dashboards')
for k in range(len(dashes)): print(f'CHK {k+1}:', names[k*G:(k+1)*G])
