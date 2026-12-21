
(function(){
  const root=document.getElementById('leaps-lab');
  if(!root)return;
  const el=id=>document.getElementById(id);
  const datasets={SPY:window.LEAPS_GRID,QQQ:window.QQQ_LEAPS_GRID};
  const metadata={
    SPY:{years:'2008–2025',start:'2008-01-02',end:'2025-12-12',period:'Jan 2, 2008 – Dec 12, 2025',description:'Philipp D. Dubach historical SPY options dataset. Four exchange sessions lacked quotes. The strict two-year baseline had no qualifying fills in 2008–09.'},
    QQQ:{years:'2011–2025',start:'2011-03-23',end:'2025-12-12',period:'Mar 23, 2011 – Dec 12, 2025',description:'Philipp D. Dubach historical QQQ options dataset; first available quotes Mar 23, 2011. Six exchange sessions lacked quotes. The source ends Dec 15, 2025; the backtest stops Dec 12 to match SPY’s end date. Strict 36-month availability is sparse, including years with no qualifying near-ATM 36-month quotes.'}
  };
  const symbolControl=el('le-symbol');
  const keys=['tenor','strike','target','roll'];
  const controls=keys.map(k=>el('le-'+k));
  const vis={full:true,median:true,outer:true,inner:true,target:true,paths:true,profitExit:true,rollExit:true,expiryExit:true};
  const fmt=(n,d=1)=>n==null?'—':Number(n).toFixed(d);
  const pct=(n,d=2,plus=false)=>n==null?'—':(plus&&n>0?'+':'')+fmt(n,d)+'%';
  const dollar=n=>n==null?'—':'$'+fmt(n,2);
  const money=n=>n==null?'—':new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:0}).format(n);
  const compactMoney=n=>n==null?'—':n>=1e6?'$'+fmt(n/1e6,2)+'M':money(n);
  let current=null,pinned=false,pathData=null,pathRequest=0,pathKey=null;
  const pathCache=new Map();
  const query=new URLSearchParams(location.search);
  if(query.get("symbol")==="SPY" || (!query.has("symbol") && query.has("tenor")))symbolControl.value="SPY";
  for(let i=0;i<keys.length;i++){
    const v=query.get(keys[i]);if(v!==null&&Array.from(controls[i].options).some(o=>o.value===v))controls[i].value=v;
  }
  function selected(){
    return controls.map(c=>Number(c.value));
  }
  function loadPaths(symbol,key,s){
    const fullKey=symbol+':'+key;
    if(fullKey===pathKey)return;
    pathKey=fullKey;pathData=null;
    const request=++pathRequest;
    const status=el('le-path-status');
    el('le-path-winner').textContent=pct(s?.[10],2,true);
    el('le-path-loser').textContent=pct(s?.[11],2,true);
    el('le-path-hold').textContent=s?.[12]!=null?s[12]+' days':'—';
    el('le-exit-profit-label').textContent='Profit exits ('+(s?.[16]??0)+')';
    el('le-exit-roll-label').textContent='Roll exits ('+(s?.[17]??0)+')';
    const expiryCount=(s?.[5]??0)-(s?.[16]??0)-(s?.[17]??0);
    el('le-expiry-legend').hidden=expiryCount<=0;
    el('le-exit-expiry-label').textContent='Expiration exits ('+expiryCount+')';
    if(!s?.[5]){status.textContent='No closed fills to plot.';return;}
    status.textContent=s[5].toLocaleString()+' closed fills · Loading individual paths…';
    function accept(data){
      if(request!==pathRequest)return;
      if(!data||!Array.isArray(data.fills)||data.fills.length!==s[5]||![1,7].includes(data.step))throw new Error('Unexpected path data');
      pathData=data;
      status.textContent=data.fills.length.toLocaleString()+' closed fills · '+(data.step===1?'Daily calendar marks':'7-day sampled marks')+' · Exact exit dates';
      chart();
    }
    if(pathCache.has(fullKey)){accept(pathCache.get(fullKey));return;}
    fetch('paths/'+symbol+'/'+key.replaceAll('|','-')+'.json.gz?v=5').then(async response=>{
      if(!response.ok)throw new Error('Trade paths unavailable');
      const buffer=await response.arrayBuffer(),bytes=new Uint8Array(buffer);
      const plain=bytes[0]===31&&bytes[1]===139
        ?await new Response(new Blob([buffer]).stream().pipeThrough(new DecompressionStream('gzip'))).text()
        :new TextDecoder().decode(buffer);
      const data=JSON.parse(plain);
      if(data.fills.length!==s[5])throw new Error('Trade count mismatch');
      if(pathCache.size>=12)pathCache.delete(pathCache.keys().next().value);
      pathCache.set(fullKey,data);accept(data);
    }).catch(()=>{if(request===pathRequest)status.textContent='Individual paths could not load. Percentiles and account statistics are still available.'});
  }
  function chart(){
    if(!window.d3||!current||!current.p.length)return;
    let data=current.p;
    let target=Number(controls[2].value);
    const w=Math.max(260,el('le-chart').getBoundingClientRect().width),h=w<450?315:420;
    const mg={l:65,r:14,t:15,b:46},pw=w-mg.l-mg.r,ph=h-mg.t-mg.b;
    const svg=d3.select(el('le-svg')).attr('viewBox',`0 0 ${w} ${h}`);
    svg.selectAll('*').remove();
    const g=svg.append('g').attr('transform',`translate(${mg.l},${mg.t})`);
    const all=data.flatMap(d=>d.slice(1,7).filter(v=>v!==null));
    all.push(100);if(target>0)all.push(100+target);
    if(pathData)for(const f of pathData.fills){
      if(vis.paths)for(const v of f[6])all.push(v/10);
      if(vis.paths||vis[['profitExit','rollExit','expiryExit'][f[2]]])all.push(f[1]);
    }
    const ext=d3.extent(all),pad=Math.max(5,(ext[1]-ext[0])*.06);
    const x=d3.scaleLinear().domain([0,Math.max(1,data[data.length-1][0])]).range([0,pw]);
    const y=d3.scaleLinear().domain([Math.max(0,ext[0]-pad),ext[1]+pad]).nice(5).range([ph,0]);
    g.append('rect').attr('data-chart-frame','').attr('width',pw).attr('height',ph).attr('fill','none').attr('stroke','var(--border)');
    g.append('g').call(d3.axisLeft(y).ticks(5).tickSize(-pw).tickFormat(d=>'$'+d)).call(g=>g.select('.domain').remove());
    g.append('g').attr('transform',`translate(0,${ph})`).call(d3.axisBottom(x).ticks(w<450?4:6).tickFormat(d3.format('d')));
    svg.append('text').attr('class','axis-title').attr('data-axis','x').attr('x',mg.l+pw/2).attr('y',h-8).attr('text-anchor','middle').text('Calendar days since purchase');
    svg.append('text').attr('class','axis-title').attr('data-axis','y').attr('transform',`translate(14,${mg.t+ph/2}) rotate(-90)`).attr('text-anchor','middle').text('Value per $100 invested');
    let clipId='leaps-plot-clip';
    svg.append('defs').append('clipPath').attr('id',clipId).append('rect').attr('width',pw).attr('height',ph);
    const marks=g.append('g').attr('clip-path',`url(#${clipId})`);
    // Draw each realized fill underneath the percentile bands. No post-sale continuation.
    if(pathData&&vis.paths){
      const line=d3.line().x(d=>x(d[0])).y(d=>y(d[1]));
      const opacity=Math.max(.035,Math.min(.22,24/Math.sqrt(pathData.fills.length)/10));
      marks.append('g').attr('data-individual-trades','').attr('fill','none').attr('stroke','#8b9dad').attr('stroke-width',.85).attr('stroke-opacity',opacity)
        .selectAll('path').data(pathData.fills).join('path')
        .attr('d',f=>line([...f[6].map((v,i)=>[i*pathData.step,v/10]),[f[0],f[1]]]));
    }
    const band=(lo,hi,opacity)=>marks.append('path').datum(data).attr('d',d3.area().defined(d=>d[lo]!==null&&d[hi]!==null).x(d=>x(d[0])).y0(d=>y(d[lo])).y1(d=>y(d[hi]))).attr('fill','var(--viz-series-1)').attr('opacity',opacity);
    if(vis.outer)band(1,5,.18);
    if(vis.inner)band(2,4,.33);
    marks.append('line').attr('x1',0).attr('x2',pw).attr('y1',y(100)).attr('y2',y(100)).attr('stroke','var(--muted-foreground)').attr('stroke-dasharray','2,4').attr('opacity',.65);
    if(vis.target&&target>0)marks.append('line').attr('x1',0).attr('x2',pw).attr('y1',y(100+target)).attr('y2',y(100+target)).attr('stroke','var(--viz-series-3)').attr('stroke-dasharray','5,4').attr('stroke-width',1.4);
    const series=(i,color,width)=>marks.append('path').datum(data).attr('fill','none').attr('stroke',color).attr('stroke-width',width).attr('d',d3.line().defined(d=>d[i]!==null).x(d=>x(d[0])).y(d=>y(d[i])));
    if(vis.median)series(3,'var(--viz-series-1)',2.3);
    if(vis.full)series(6,'var(--viz-series-2)',2.8);
    const exitKinds=['profitExit','rollExit','expiryExit'];
    const exitColors=['#378b5b','#c57648','#6b7280'];
    const exitMarks=pathData?pathData.fills.filter(f=>vis[exitKinds[f[2]]]):[];
    if(exitMarks.length){
      const symbols=[d3.symbolCircle,d3.symbolDiamond,d3.symbolSquare];
      const size=pathData.fills.length>600?12:27;
      marks.append('g').attr('data-actual-exits','').selectAll('path').data(exitMarks).join('path')
        .attr('transform',f=>'translate('+x(f[0])+','+y(f[1])+')')
        .attr('d',f=>d3.symbol().type(symbols[f[2]]).size(size)())
        .attr('fill',f=>exitColors[f[2]]).attr('fill-opacity',.75).attr('stroke','#fff').attr('stroke-width',.35);
    }
    if(vis.full){
      const last=data[data.length-1];
      const valueLabel=g.append('text').attr('class','path-end-label').attr('text-anchor','end').attr('x',pw-5).attr('y',Math.max(12,y(last[6])-9)).text(dollar(100+current.s[7]));
      valueLabel.attr('paint-order','stroke').attr('stroke','white').attr('stroke-width',4).attr('stroke-linejoin','round');
    }
    const hover=g.append('g').attr('visibility','hidden').attr('pointer-events','none');
    const guide=hover.append('line').attr('data-chart-hover-guide','').attr('y1',0).attr('y2',ph).attr('stroke','var(--foreground)').attr('stroke-opacity',.55).attr('stroke-dasharray','2,3');
    const a=hover.append('circle').attr('data-chart-hover-marker','').attr('r',3.5).attr('fill','var(--viz-series-2)').attr('stroke','var(--background)');
    const b=hover.append('circle').attr('data-chart-hover-marker','').attr('r',3.5).attr('fill','var(--viz-series-1)').attr('stroke','var(--background)');
    const tip=el('le-tooltip');tip.hidden=true;pinned=false;
    const interp=(i,t)=>{
      const j=d3.bisector(d=>d[0]).left(data,t);
      if(j===0)return data[0][i];
      if(j>=data.length)return data[data.length-1][i];
      const A=data[j-1],B=data[j];
      if(A[i]===null||B[i]===null)return null;
      return A[i]+(B[i]-A[i])*(t-A[0])/(B[0]-A[0]);
    };
    function show(event){
      const px=Math.max(0,Math.min(pw,d3.pointer(event,g.node())[0])),day=x.invert(px),full=interp(6,day),median=interp(3,day),n=interp(7,day);
      guide.attr('x1',px).attr('x2',px);hover.attr('visibility','visible');
      for(const [c,v,ok] of [[a,full,vis.full],[b,median,vis.median]])c.attr('visibility',ok&&v!==null?'visible':'hidden').attr('cx',px).attr('cy',v===null?0:y(v));
      const pieces=[`<b>Day ${Math.round(day)}</b>`];
      if(vis.full)pieces.push(`All fills mean: ${dollar(full)}`);
      if(vis.median)pieces.push(`Remaining median: ${dollar(median)}`);
      if(vis.outer&&interp(1,day)!==null)pieces.push(`10–90%: ${dollar(interp(1,day))}–${dollar(interp(5,day))}`);
      if(vis.inner&&interp(2,day)!==null)pieces.push(`25–75%: ${dollar(interp(2,day))}–${dollar(interp(4,day))}`);
      pieces.push(`Fills remaining: ${Math.round(n)}`);
      if(exitMarks.length){
        const py=d3.pointer(event,g.node())[1];let nearest=null,dist=100;
        for(const f of exitMarks){
          const dx=x(f[0])-px,dy=y(f[1])-py,dd=dx*dx+dy*dy;
          if(dd<dist){nearest=f;dist=dd;}
        }
        if(nearest){
          const f=nearest;
          pieces.push('<b>'+['Profit exit','Roll exit','Expiration exit'][f[2]]+': '+pct(f[1]-100,2,true)+'</b>');
          pieces.push('Purchased: '+f[3]+' · held '+f[0]+' days');
          pieces.push('Strike: $'+fmt(f[5],2)+' · '+f[4]+' contract'+(f[4]===1?'':'s'));
        }
      }
      tip.innerHTML=pieces.join('<br>');tip.hidden=false;
      tip.style.left=Math.max(4,Math.min(w-tip.offsetWidth-4,mg.l+px+12))+'px';tip.style.top=(mg.t+8)+'px';
    }
    g.append('rect').attr('data-chart-hit','').attr('data-chart-hover-overlay','cross-series').attr('class','cursor-interaction').attr('width',pw).attr('height',ph).attr('fill','transparent')
      .on('pointermove',event=>{if(!pinned)show(event)})
      .on('pointerleave',()=>{if(!pinned){tip.hidden=true;hover.attr('visibility','hidden')}})
      .on('click',event=>{pinned=!pinned;if(pinned)show(event);else{tip.hidden=true;hover.attr('visibility','hidden')}});
    // Separate, aligned risk-set plot.
    const cw=Math.max(260,el('le-count-chart').getBoundingClientRect().width),ch=136,cg={l:65,r:14,t:12,b:40},cpw=cw-cg.l-cg.r,cph=ch-cg.t-cg.b;
    const cs=d3.select(el('le-count-svg')).attr('viewBox',`0 0 ${cw} ${ch}`);cs.selectAll('*').remove();
    const c=cs.append('g').attr('transform',`translate(${cg.l},${cg.t})`);
    const cx=d3.scaleLinear().domain(x.domain()).range([0,cpw]),cy=d3.scaleLinear().domain([0,Math.max(1,data[0][7])]).nice(3).range([cph,0]);
    c.append('rect').attr('data-chart-frame','').attr('width',cpw).attr('height',cph).attr('fill','none').attr('stroke','var(--border)');
    c.append('g').call(d3.axisLeft(cy).ticks(3).tickFormat(d3.format('d')).tickSize(-cpw)).call(g=>g.select('.domain').remove());
    c.append('g').attr('transform',`translate(0,${cph})`).call(d3.axisBottom(cx).ticks(cw<450?4:6).tickFormat(d3.format('d')));
    c.append('path').datum(data).attr('fill','var(--viz-series-1)').attr('opacity',.18).attr('d',d3.area().x(d=>cx(d[0])).y0(cph).y1(d=>cy(d[7])));
    c.append('path').datum(data).attr('fill','none').attr('stroke','var(--viz-series-1)').attr('stroke-width',1.8).attr('d',d3.line().x(d=>cx(d[0])).y(d=>cy(d[7])));
    cs.append('text').attr('class','axis-title').attr('data-axis','y').attr('transform',`translate(14,${cg.t+cph/2}) rotate(-90)`).attr('text-anchor','middle').text('Fills left');
    cs.append('text').attr('class','axis-title').attr('data-axis','x').attr('x',cg.l+cpw/2).attr('y',ch-5).attr('text-anchor','middle').text('Calendar days');
    el('le-svg').setAttribute('aria-label',`Historical trade value distribution. ${pathData?pathData.fills.length+' individual closed fill paths and actual exit markers. ':''}Average realized trade return ${pct(current.s[7])}.`);
  }
  function update(){
    const tenor=Number(controls[0].value);
    for(const opt of controls[3].options)opt.disabled=Number(opt.value)>=tenor;
    if(Number(controls[3].value)>=tenor)controls[3].value=String(9);
    const symbol=symbolControl.value,meta=metadata[symbol],data=datasets[symbol]||{};
    const values=selected(),key=values.join('|');current=data[key]||null;
    el('le-title').textContent=symbol+' LEAPS Research Lab';
    document.title=symbol+' LEAPS Research Lab';
    el('le-header-years').textContent=meta.years;
    el('le-count-label').textContent=symbol+' backtests';
    el('le-strike-label').textContent='Strike / '+symbol+' price';
    el('le-period-label').textContent=meta.period;
    el('le-data-description').textContent=meta.description;
    const warning=el('le-quote-warning');
    warning.hidden=symbol!=='QQQ';
    warning.textContent=symbol==='QQQ'?(key==='24|100|65|12'
        ?'QQQ baseline data caution: 15,415 missing or invalid quote lot-days. The modeled 95.51% maximum drawdown includes missing-quote zero marks; carrying the last valid bid indefinitely instead produced an 84.14% drawdown and 47.01% CAGR. This sensitivity is diagnostic, not a more reliable pricing model. The matching-period SPY options-only baseline CAGR was 32.24%.'
        :'QQQ has contract-specific quote gaps and sparse long-dated coverage. Missing-quote zero marks can exaggerate drawdowns and distort daily return metrics; purchases and sales still require historical executable quotes.'):'';
    const url=new URL(location.href);url.searchParams.set('symbol',symbol);keys.forEach((k,i)=>url.searchParams.set(k,values[i]));history.replaceState(null,'',url);
    el('le-tooltip').hidden=true;
    const alert=el('le-alert');
    alert.hidden=!!current&&!current.error;alert.textContent=current&&current.error?'Backtest unavailable for these settings.':'No results for this combination.';
    if(!current||current.error){loadPaths(symbol,key,null);current=null;el('le-svg').replaceChildren();el('le-count-svg').replaceChildren();for(const id of ['le-avg','le-win','le-cagr','le-active-cagr','le-ending','le-max-dd'])el(id).textContent='—';el('le-table').replaceChildren();return}
    const s=current.s,a=current.a||{};
    loadPaths(symbol,key,s);
    el('le-avg').textContent=pct(s[7],2,true);el('le-win').textContent=pct(s[9]);el('le-cagr').textContent=pct(s[0]);
    el('le-active-cagr').textContent=pct(a.active_cagr);
    el('le-ending').textContent=compactMoney(s[3]);
    el('le-max-dd').textContent=pct(s[1]);
    el('le-target-legend').hidden=!values[2];
    const rows=[
      ['Buy executions',a.buys??'—'],['First purchase',a.first_buy??'—'],['Actual strike / '+symbol+' (median at fill)',pct(a.actual_strike_median)],['Actual strike / '+symbol+' (range at fill)',a.actual_strike_min!=null?`${pct(a.actual_strike_min)} – ${pct(a.actual_strike_max)}`:'—'],['Closed fills',s[5]],['Open lots at end',s[6]],['Profit / roll exits',`${s[16]??'—'} / ${s[17]??'—'}`],
      ['Median realized return',pct(s[8],2,true)],['Average winner',pct(s[10],2,true)],['Average loser',pct(s[11],2,true)],
      ['Premium-weighted net return (closed fills)',pct(s[13],2,true)],['Best / worst exit',`${pct(s[14],2,true)} / ${pct(s[15],2,true)}`],
      ['Median holding period',s[12]!=null?s[12]+' days':'—'],['Average holding period (per fill)',a.mean_hold!=null?Math.round(a.mean_hold)+' days':'—'],['Realized options P/L',money(a.net_realized_pnl)],['Unrealized options P/L',money(a.open_unrealized_pnl)],['Premium paid on closed fills',money(a.total_premium_paid)],['Total commissions',money(a.commission)],['Average account in options',pct(a.avg_weight)],['Options account Sharpe (0% RF)',fmt(s[2],3)],['Ending account balance',money(s[3])]
    ];
    if(a.missing_marks!=null)rows.splice(rows.length-2,0,['Missing/invalid quote lot-days',a.missing_marks.toLocaleString('en-US')],['Stale quote lot-days',a.stale_marks.toLocaleString('en-US')]);
    el('le-table').replaceChildren(...rows.map(([a,b])=>{const tr=document.createElement('tr'),td=document.createElement('td'),v=document.createElement('td');td.textContent=a;v.textContent=b;v.className='text-end tabular-nums';tr.append(td,v);return tr}));
    if(!current.p.length){el('le-svg').replaceChildren();el('le-count-svg').replaceChildren();alert.hidden=false;alert.textContent='No closed trades for this combination. The account result may still include cash and open options.';return}
    chart();
  }
  for(const c of [symbolControl,...controls])c.addEventListener('change',update);
  el('le-reset').addEventListener('click',()=>{['24','100','65','12'].forEach((v,i)=>controls[i].value=v);update()});
  el('le-export').addEventListener('click',()=>{
    if(!current||current.error)return;
    const values=selected();
    const symbol=symbolControl.value,meta=metadata[symbol];
    const config=['symbol','start','end',...keys].join(',')+'\n'+[symbol,meta.start,meta.end,...values].join(',')+'\n\n';
    const stats=['leaps_account_cagr_pct','max_drawdown_pct','sharpe','ending_nav_usd','average_delta_notional_to_account_nav','closed_fills','open_lots','average_return_pct','median_return_pct','win_rate_pct','average_winner_pct','average_loser_pct','median_hold_days','premium_weighted_return_pct','best_return_pct','worst_return_pct','profit_exits','roll_exits'];
    const audit=current.a||{};const auditStats={...audit,starting_options_cash_usd:50000};
    const csv=config+stats.join(',')+'\n'+current.s.join(',')+'\n\n'+Object.keys(auditStats).join(',')+'\n'+Object.values(auditStats).map(v=>v??'').join(',')+'\n\n'+'days,p10,p25,median,p75,p90,all_fills_mean,remaining_fills\n'+current.p.map(r=>r.join(',')).join('\n');
    const blob=new Blob([csv],{type:'text/csv;charset=utf-8'}),href=URL.createObjectURL(blob);const a=document.createElement('a');a.href=href;a.download=symbol+'_LEAPS_'+values.join('_')+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(href),1000);
  });
  for(const b of root.querySelectorAll('[data-series]'))b.addEventListener('click',()=>{const k=b.dataset.series;vis[k]=!vis[k];b.setAttribute('aria-pressed',String(vis[k]));chart()});
  const obs=new ResizeObserver(()=>chart());obs.observe(el('le-chart'));
  update();
})();
