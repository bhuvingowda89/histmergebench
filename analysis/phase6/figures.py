"""Dependency-free SVG figures from Phase 6 numerical tables."""

import csv
from html import escape
from pathlib import Path


def rows(path):
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def csv_out(path, data):
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def svg(path, width, height, title, caption, shapes):
    source = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
              '<rect width="100%" height="100%" fill="#ffffff"/>',
              '<style>text{font-family:Arial,Helvetica,sans-serif;fill:#17253b} .title{font-size:22px;font-weight:700}.label{font-size:13px}.small{font-size:11px}.axis{stroke:#43536b;stroke-width:1}.grid{stroke:#dce4ed;stroke-width:1}</style>',
              f'<text x="42" y="38" class="title">{escape(title)}</text>']
    source.extend(shapes)
    source.append(f'<text x="42" y="{height-22}" class="small">{escape(caption)}</text>')
    source.append('</svg>')
    path.write_text("\n".join(source) + "\n")


def line(x1,y1,x2,y2,klass="axis",extra=""):
    return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" class="{klass}" {extra}/>'


def text(x,y,value,klass="label",anchor="start",extra=""):
    return f'<text x="{x}" y="{y}" class="{klass}" text-anchor="{anchor}" {extra}>{escape(str(value))}</text>'


def rect(x,y,w,h,fill,extra=""):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" {extra}/>'


def circle(x,y,r,fill,extra=""):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" {extra}/>'


def primary(out):
    data = rows(out / "PRIMARY_FILE_EFFECTS.csv")
    values = sorted(float(x["effect_local_minus_merge"])*100 for x in data)
    csv_out(out / "FIGURE_1_DATA.csv", [{"rank":i+1,"risk_difference_percentage_points":v} for i,v in enumerate(values)])
    shapes=[]; x0,y0,w,h=82,72,980,380
    for tick in (-25,-20,-15,-10,-5,0):
        y=y0+h-(tick+25)/25*h
        shapes += [line(x0,y,x0+w,y,"grid"),text(x0-12,y+4,tick,"small","end")]
    shapes += [line(x0,y0,x0,y0+h),line(x0,y0+h,x0+w,y0+h),text(36,260,"RD (pp)","label",extra='transform="rotate(-90 36 260)"')]
    y5=y0+h-20/25*h
    shapes += [line(x0,y5,x0+w,y5,"axis",'stroke-dasharray="6 4" stroke="#c05b38"'),
               text(x0+w-5,y5-7,"Predeclared 5 pp relevance", "small","end")]
    points=[]
    for i,v in enumerate(values):
        x=x0+i/(len(values)-1)*w; y=y0+h-(v+25)/25*h
        points.append(f"{x:.1f},{y:.1f}")
    shapes.append(f'<polyline points="{" ".join(points)}" fill="none" stroke="#087a83" stroke-width="2.4"/>')
    for i in (0,67,134,201,267): shapes.append(text(x0+i/267*w,y0+h+22,i+1,"small","middle"))
    shapes.append(text(x0+w/2,y0+h+46,"File cluster, sorted by paired effect","label","middle"))
    svg(out/"FIGURE_1_PRIMARY_FILES.svg",1100,560,"Primary paired file effects",
        "268 file clusters; local minus merge risk difference. Contracts and cohorts are correlated within file.",shapes)


def methods(out):
    original=rows(out/"PRIMARY_METHOD_MATRIX.csv")
    data=[r for r in original if r["threshold_ms"]!="ALL"]
    methods=sorted({r["method_id"] for r in data})
    cols=[(t,q) for t in (100,150,175,200,300) for q in ("0.95","0.99")]
    lookup={(r["method_id"],int(r["threshold_ms"]),r["target"]):r for r in data}
    fig=[]; shapes=[]; x0,y0,cw,rh=340,108,104,29
    for j,(t,q) in enumerate(cols):
        shapes.append(text(x0+j*cw+cw/2,85,f"{t} / {q}","small","middle"))
    for i,m in enumerate(methods):
        y=y0+i*rh
        shapes.append(text(x0-9,y+19,m,"small","end"))
        for j,(t,q) in enumerate(cols):
            r=lookup[(m,t,q)]
            cov=float(r["point_coverage_defined"] or 0)
            err=float(r["wrong_per_defined"] or 0)
            fill="#d4dae2" if cov==0 else f'rgb(255,{int(246-130*min(err/.3,1))},{int(239-165*min(err/.3,1))})'
            x=x0+j*cw
            shapes.append(rect(x,y,cw-2,rh-2,fill))
            shapes.append(text(x+cw/2,y+18,"NA" if cov==0 else f"{err*100:.0f}% / {cov*100:.0f}%","small","middle"))
            fig.append({"method_id":m,"threshold_ms":t,"target":q,"wrong_per_defined":err,
                        "point_coverage_defined":cov,"point_decided":r["point_decided"],"oracle_defined":r["oracle_defined"]})
    csv_out(out/"FIGURE_2_DATA.csv",fig)
    shapes.append(text(x0,y0+len(methods)*rh+22,"Cell: incorrect / oracle-defined %, then point coverage %. Grey = unsupported.","small"))
    svg(out/"FIGURE_2_METHOD_MATRIX.svg",1420,710,"Primary method error and coverage by cutoff / target",
        "All 18 frozen methods; 5 thresholds x 2 targets. Empty or unsupported cells are not scored as correct.",shapes)


def factorial(out):
    data=[r for r in rows(out/"SYNTHETIC_FACTOR_MAE.csv") if r["pair"]=="hetero_custom"]
    order={"source_count":["2","8","32"],"allocation":["balanced","80:20","95:5"],
           "regime":["smooth_positive","near_threshold_bimodal","heavy_tail","source_mixture_shift"]}
    data.sort(key=lambda r:(list(order).index(r["factor"]),order[r["factor"]].index(r["level"])))
    fig=[{"factor":r["factor"],"level":r["level"],"mean_mae_difference_pp":float(r["mean_effect"])*100,
          "q25_pp":float(r["q25_effect"])*100,"q75_pp":float(r["q75_effect"])*100,
          "realizations":r["eligible_realizations"]} for r in data]
    csv_out(out/"FIGURE_3_DATA.csv",fig)
    shapes=[]; y0,h=100,360
    values=[v for r in fig for v in (r["mean_mae_difference_pp"],r["q25_pp"],r["q75_pp"])]
    low=min(0,min(values)); high=max(0,max(values)); pad=max(.2,(high-low)*.12)
    low-=pad; high+=pad
    fy=lambda v:y0+h-(v-low)/(high-low)*h
    for i in range(5):
        tick=low+(high-low)*i/4; y=fy(tick)
        shapes += [line(82,y,1130,y,"grid"),text(70,y+4,f"{tick:.1f}","small","end")]
    shapes.append(text(32,280,"MAE difference (pp)","label",extra='transform="rotate(-90 32 280)"'))
    panel_starts={"source_count":100,"allocation":455,"regime":785}
    for factor,levels in order.items():
        start=panel_starts[factor]
        shapes.append(text(start+145,76,factor.replace("_"," ").title(),"label","middle"))
        width=290
        for i,level in enumerate(levels):
            r=next(x for x in fig if x["factor"]==factor and x["level"]==level)
            x=start+(i+.5)*width/len(levels)
            shapes += [line(x,fy(r["q25_pp"]),x,fy(r["q75_pp"]),"axis",'stroke-width="4" stroke="#2b7689"'),
                       circle(x,fy(r["mean_mae_difference_pp"]),5,"#c65338"),
                       text(x,y0+h+23,{"smooth_positive":"smooth","near_threshold_bimodal":"bimodal",
                            "heavy_tail":"heavy tail","source_mixture_shift":"mixture shift"}.get(level,level),"small","middle")]
    svg(out/"FIGURE_3_FACTORIAL.svg",1180,535,"Synthetic heterogeneous-custom MAE contrast",
        "Local minus merge compliance MAE, in percentage points; dots mean, bars seed IQR. Seeds recur across cells.",shapes)


def bounds(out):
    data=[r for r in rows(out/"PRIMARY_METHOD_MATRIX.csv") if r["threshold_ms"]=="ALL"]
    fig=[{"method_id":r["method_id"],"mean_bound_width":r["bound_mean_width"],
          "bound_decision_coverage":r["bound_decision_coverage"],"point_coverage":r["point_coverage_defined"]}
         for r in data]
    csv_out(out/"FIGURE_4_DATA.csv",fig)
    shapes=[]; x0,y0,w,h=85,75,940,390
    for v in (0,.25,.5,.75,1):
        x=x0+v*w; y=y0+h-v*h
        shapes += [line(x,y0,x,y0+h,"grid"),line(x0,y,x0+w,y,"grid"),
                   text(x,y0+h+18,f"{v:.2f}","small","middle"),text(x0-10,y+4,f"{v:.2f}","small","end")]
    shapes += [text(x0+w/2,y0+h+45,"Mean valid bound width (compliance fraction)","label","middle"),
               text(34,270,"Bound decision coverage","label",extra='transform="rotate(-90 34 270)"')]
    for r in fig:
        if r["mean_bound_width"] in ("","None") or r["bound_decision_coverage"] in ("","None"):
            continue
        x=x0+float(r["mean_bound_width"])*w; y=y0+h-float(r["bound_decision_coverage"])*h
        color="#087a83" if r["method_id"].endswith("_local") else "#d06a44" if r["method_id"].endswith("_merge") else "#596d98"
        shapes.append(circle(x,y,5,color))
        if r["method_id"] in {"hetero_custom_local","hetero_custom_merge","aligned_classic_cumulative","counter_200ms"}:
            label={"hetero_custom_local":"hetero local","hetero_custom_merge":"hetero merge",
                   "aligned_classic_cumulative":"aligned classic","counter_200ms":"counter 200 ms"}[r["method_id"]]
            shapes.append(text(x+7,y-7,label,"small"))
    for i,(name,color) in enumerate((("local","#087a83"),("merge","#d06a44"),("control","#596d98"))):
        shapes += [circle(740+i*105,60,5,color),text(752+i*105,64,name,"small")]
    svg(out/"FIGURE_4_BOUNDS.svg",1150,555,"Primary bounds: precision versus decision availability",
        "One point per method across 26,800 cases. Bound containment was audited separately.",shapes)


def temporal(out):
    data=rows(out/"TEMPORAL_SCENARIOS.csv")
    fig=[]; shapes=[]; x0,y0,w,h=85,100,1090,410; bw=62
    palette=[("correct_value","#087a83"),("wrong_value","#d35d43"),("guarded","#e8b44b"),("other_nonvalue","#8a98a8")]
    for i,r in enumerate(data):
        correct=int(r["local_correct"]); wrong=int(r["local_false_breach"])+int(r["local_missed_breach"])
        guarded=sum(int(r[x]) for x in ("guard_incomplete","guard_duplicate","guard_reset"))
        other=int(r["planned_windows"])-correct-wrong-guarded
        fig.append({"scenario_type":r["scenario_type"],"correct_value":correct,"wrong_value":wrong,
                    "guarded":guarded,"other_nonvalue":other,"planned_windows":r["planned_windows"]})
        x=x0+i*77; bottom=y0+h
        for key,color in palette:
            count=fig[-1][key]
            height=count/54*h
            bottom-=height
            shapes.append(rect(x,bottom,bw,height,color))
        shapes.append(text(x+bw/2,y0+h+16,r["scenario_type"].replace("_"," "),"small","end",
                           f'transform="rotate(-48 {x+bw/2} {y0+h+16})"'))
    csv_out(out/"FIGURE_5_DATA.csv",fig)
    for tick in (0,18,36,54):
        y=y0+h-tick/54*h
        shapes += [line(x0-5,y,x0+w,y,"grid"),text(x0-10,y+4,tick,"small","end")]
    for i,(key,color) in enumerate(palette):
        shapes += [rect(640+i*140,65,14,14,color),text(660+i*140,77,key.replace("_"," "),"small")]
    svg(out/"FIGURE_5_TEMPORAL.svg",1240,680,"Temporal rate outcomes by migration scenario",
        "54 windows per scenario. Guarded windows are unavailable decisions, not demonstrated prevented errors.",shapes)


def resource(out):
    data=rows(out/"RESOURCE_SUMMARY.csv")
    lookup={(r["workload"],r["arm"],r["metric"]):float(r["median"]) for r in data if r["median"] not in ("","None")}
    workloads=sorted({r["workload"] for r in data}); arms=sorted({r["arm"] for r in data})
    fig=[]; shapes=[]
    colors=dict(zip(arms,("#536b92","#a65b70","#0b7f85","#e69f31","#697d29",
                          "#8457a1","#ce5d48","#4e85c6","#b77a36")))
    x0,y0,w,h=90,80,1000,390
    for mode in workloads:
        for arm in arms:
            wire=lookup[(mode,arm,"wire_snappy_bytes")]/1024
            error=lookup[(mode,arm,"primary_abs_error_200ms")]*100
            qms=lookup[(mode,arm,"primary_steady_p50_ms")]
            fig.append({"workload":mode,"arm":arm,"median_wire_snappy_kib":wire,
                        "median_primary_abs_error_pp":error,"median_primary_query_p50_ms":qms})
    csv_out(out/"FIGURE_6_DATA.csv",fig)
    xmax=max(r["median_wire_snappy_kib"] for r in fig)*1.12
    ymax=max(r["median_primary_abs_error_pp"] for r in fig)*1.2 or 1
    for i in range(6):
        x=x0+i*w/5; y=y0+h-i*h/5
        shapes += [line(x,y0,x,y0+h,"grid"),line(x0,y,x0+w,y,"grid"),
                   text(x,y0+h+19,f"{xmax*i/5:.0f}","small","middle"),
                   text(x0-12,y+4,f"{ymax*i/5:.1f}","small","end")]
    for r in fig:
        x=x0+r["median_wire_snappy_kib"]/xmax*w
        y=y0+h-r["median_primary_abs_error_pp"]/ymax*h
        if r["workload"] == workloads[0]:
            shapes.append(circle(x,y,6,colors[r["arm"]],'stroke="#1b2634" stroke-width=".6"'))
        else:
            shapes.append(rect(x-5,y-5,10,10,colors[r["arm"]],'stroke="#1b2634" stroke-width=".6"'))
    shapes += [text(x0+w/2,y0+h+48,"Median Snappy payload (KiB per run)","label","middle"),
               text(33,275,"Median abs error (pp)","label",extra='transform="rotate(-90 33 275)"')]
    shapes += [circle(760,58,6,"#536b92"),text(774,62,workloads[0],"small"),
               rect(945,53,10,10,"#536b92"),text(962,62,workloads[1],"small")]
    for i,arm in enumerate(arms):
        x=95+(i%3)*330; y=555+(i//3)*22
        shapes += [circle(x,y-4,5,colors[arm]),text(x+12,y,arm,"small")]
    svg(out/"FIGURE_6_RESOURCE.svg",1150,660,"Matched resource accuracy and wire size at 200 ms",
        "Medians over 5 matched seed runs per workload/arm; colors identify arms. Query timing is in FIGURE_6_DATA.csv.",shapes)


def render(out):
    primary(out)
    methods(out)
    factorial(out)
    bounds(out)
    temporal(out)
    resource(out)
    (out/"FIGURE_CAPTIONS.md").write_text(
        "# Phase 6 figure captions\n\n"
        "1. Primary file-level paired risk difference, local minus merge, 268 equally weighted clusters.\n\n"
        "2. All 18 methods by five fixed cutoffs and two targets: wrong per oracle-defined and point coverage. Grey means unavailable.\n\n"
        "3. Synthetic heterogeneous-custom paired compliance MAE difference by predeclared factor level; bars are seed-level IQR, with reused seeds across cells.\n\n"
        "4. Primary mean valid bound width against bound decision coverage; unsupported methods are absent from bounded scatter.\n\n"
        "5. Temporal local rate decisions by scenario; guards shown as abstention, windows overlap.\n\n"
        "6. Resource median Snappy payload and exact 200 ms point error by workload/arm, five matched runs each. No population cost ranking.\n")
