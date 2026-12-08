"""Static engineering figure for the three PCB test fixtures. Requires matplotlib."""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle, Circle, FancyBboxPatch
from matplotlib.lines import Line2D

OUT = Path(__file__).resolve().parent / "assets"
OUT.mkdir(exist_ok=True)
W, H = 1600, 650
fig = plt.figure(figsize=(16, 6.5), dpi=100, facecolor="#ffffff")
ax = fig.add_axes([0, 0, 1, 1])
ax.set(xlim=(0,W), ylim=(H,0))
ax.set_axis_off()
navy, muted, line = "#122e44", "#486176", "#cfdae2"
board, wall, white = "#197969", "#476781", "#ffffff"

def txt(x,y,s,size=16,c=navy,bold=False,align="left",family="DejaVu Sans"):
    ax.text(x,y,s,va="center",ha=align,color=c,fontsize=size*0.72,
            fontfamily=family,fontweight="bold" if bold else "normal",zorder=9)

def rect(x,y,w,h,fc,ec="none",lw=1,r=0,**kw):
    if r:
        ax.add_patch(FancyBboxPatch((x,y),w,h,boxstyle=f"round,pad=0,rounding_size={r}",
                                     fc=fc,ec=ec,lw=lw,**kw))
    else:
        ax.add_patch(Rectangle((x,y),w,h,fc=fc,ec=ec,lw=lw,**kw))

def ln(x0,y0,x1,y1,c=line,lw=1,ls="-"):
    ax.add_line(Line2D([x0,x1],[y0,y1],color=c,lw=lw,linestyle=ls,zorder=8))

def dot(x,y,r,fc,ec="none",lw=1):
    ax.add_patch(Circle((x,y),r,facecolor=fc,edgecolor=ec,lw=lw,zorder=7))

txt(46,46,"MECHANICAL CAD    /    STATIC FIT CHECK",17,"#116b61",True)
txt(44,105,"Will a 46 mm PCB fit?",48,navy,True)
txt(1554,50,"STEP + STL",19,navy,True,"right")
txt(1554,102,"Same board, three enclosure widths",23,muted,False,"right")
ln(44,154,1556,154,navy,1.7)

txt(46,199,"Top view",24,navy,True)
txt(46,239,"PCB  46 × 30 × 1.6 mm",19,muted)
cx,cy,k = 215,383,6.15
rect(cx-25.5*k,cy-20*k,51*k,40*k,wall,r=3*k)
rect(cx-23.3*k,cy-18*k,46.6*k,36*k,"#e2ecf0",r=1.5*k)
rect(cx-23*k,cy-15*k,46*k,30*k,board)
for x in [-18,18]:
    for y in [-10,10]:
        dot(cx+x*k,cy+y*k,1.6*k,"#e2ecf0")
ln(cx-26.5*k,cy,cx+26.5*k,cy,"#b9e3db",1.2,(0,(5,4)))
dot(cx+23*k,cy,17,"none",white,4.5)
dot(cx+23*k,cy,18,"none",navy,1.6)
txt(cx,541,"Detail at the right edge",19,navy,True,"center")
txt(cx,574,"Clear case shown above",17,muted,False,"center")

data = [(45.6,"FAIL","Overlap","19.2 mm³ intersection","#ab372c","#fce9e6"),
        (46.0,"REVIEW","Contact","0 mm separation","#8c560e","#fff0d4"),
        (46.6,"PASS","Clearance","0.30 mm minimum gap","#116e59","#e0f4ec")]
for i,(width,status,desc,metric,accent,tint) in enumerate(data):
    x0 = 425+385*i
    ln(x0-20,184,x0-20,584)
    mid=x0+169
    txt(mid,199,f"{width:.1f} mm cavity",24,navy,True,"center")
    side=(width-46)/2
    info="Edges coincide" if not side else f"{abs(side):.2f} mm {desc.lower()} per side"
    txt(mid,239,info,18,muted,False,"center")
    left,right=mid-151,mid+151
    rect(left,278,302,218,"#eff4f6")
    bx=mid
    wx=bx+side*106
    rect(wx,278,right-wx,218,wall)
    rect(left,302,bx-left,1.6*106,board)
    if side<0:
        rect(wx,302,bx-wx,1.6*106,"#f37862",ec="#a12d27",lw=0.9,hatch="////")
    if side==0:
        ln(bx,302,bx,471.6,"#f5b042",3.0)
    if side>0:
        ln(bx+1,386,wx-1,386,navy,1.4)
        for sign,xx in [(1,bx+1),(-1,wx-1)]:
            for a in [-1,1]:
                ln(xx,386,xx+sign*6,386+a*4,navy,1.2)
    txt(left+59,387,"PCB",20,white,True,"center")
    txt(right-58,387,"Wall",20,white,True,"center")
    rect(mid-65,513,130,36,tint,r=6)
    txt(mid,531,status,19,accent,True,"center")
    txt(mid,575,metric,20,navy,True,"center")
ln(44,605,1556,605)
txt(46,628,"Centre section, y = 0 mm. Details share the same scale.",16,muted)
txt(1554,628,"Nominal geometry only. Tolerances and insertion path are untested.",16,muted,False,"right")
fig.savefig(OUT / "pcb-fit.png",dpi=100)
fig.savefig(OUT / "pcb-fit.svg",format="svg",metadata={"Date":None})
plt.close(fig)
