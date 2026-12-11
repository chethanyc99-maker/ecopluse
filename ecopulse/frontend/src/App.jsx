import { useEffect, useState } from 'react'
import axios from 'axios'
import { MapContainer, TileLayer, CircleMarker, Popup } from 'react-leaflet'
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts'
import { Activity, AlertTriangle, Bell, CloudSun, Droplets, Flame, Gauge, Leaf, MapPin, Menu, Plus, RefreshCw, ShieldCheck, Thermometer, Wind, X } from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const fallback = { location:'Bengaluru demo region', source_mode:'DEMO', aqi:112, pm25:38.4, pm10:71.2, temperature_c:32.1, humidity:48, wind_kmh:9.4, risk:{score:46,level:'MODERATE',recommendation:'Limit prolonged strenuous outdoor activity and monitor conditions.'} }
const trend = [{t:'08:00',v:62},{t:'09:00',v:68},{t:'10:00',v:65},{t:'11:00',v:78},{t:'12:00',v:82},{t:'13:00',v:74},{t:'14:00',v:89}]
const initialPins = [
  {name:'Central zone',lat:12.9716,lng:77.5946,level:'MODERATE',desc:'Demo particulate observation'},
  {name:'South zone',lat:12.9352,lng:77.6245,level:'HIGH',desc:'Demo heat watch'},
  {name:'West zone',lat:12.9900,lng:77.5500,level:'LOW',desc:'No active demo warning'},
  {name:'East zone',lat:12.9780,lng:77.6400,level:'MODERATE',desc:'Demo community observation'}
]
function Metric({icon:Icon,label,value,unit,sub,tone='mint'}) {
  return <div className="metric card"><div className="metric-top"><span>{label}</span><span className={`metric-icon ${tone}`}><Icon size={18}/></span></div><div className="metric-value">{value}<small>{unit}</small></div><div className="metric-sub">{sub}</div></div>
}
function App(){
  const [data,setData]=useState(fallback), [alerts,setAlerts]=useState([]), [reports,setReports]=useState([])
  const [loading,setLoading]=useState(false), [active,setActive]=useState('Overview')
  const [showForm,setShowForm]=useState(false), [toast,setToast]=useState('')
  const [form,setForm]=useState({category:'Waste burning',description:'',latitude:'12.9716',longitude:'77.5946',severity:'MEDIUM'})
  const [mobileNav,setMobileNav]=useState(false)
  async function refresh(){
    setLoading(true)
    try {
      const [d,a,r]=await Promise.all([axios.get(`${API}/api/dashboard`),axios.get(`${API}/api/alerts`),axios.get(`${API}/api/reports`)])
      setData(d.data);setAlerts(a.data);setReports(r.data)
    } catch { setToast('API offline — displaying clearly labeled demo data.') }
    finally {setLoading(false)}
  }
  useEffect(()=>{refresh()},[])
  useEffect(()=>{if(!toast)return;const t=setTimeout(()=>setToast(''),3500);return()=>clearTimeout(t)},[toast])
  async function submit(e){
    e.preventDefault()
    try {
      await axios.post(`${API}/api/reports`,{...form,latitude:Number(form.latitude),longitude:Number(form.longitude)})
      setShowForm(false);setForm({...form,description:''});await refresh();setToast('Hazard report submitted successfully.')
    } catch {setToast('Could not submit. Check that the backend is running.')}
  }
  const nav=[['Overview',Gauge],['Live Monitoring',Activity],['Risk Map',MapPin],['AI Predictions',ShieldCheck],['Citizen Reports',Flame],['Alerts & Analytics',Bell]]
  const risk=data.risk||fallback.risk
  return <div className="app-shell">
    <aside className={`sidebar ${mobileNav?'open':''}`}>
      <div className="brand"><div className="brand-mark"><Leaf size={21}/></div><div><b>ecopulse</b><span>ENVIRONMENTAL INTELLIGENCE</span></div><button className="close-nav" onClick={()=>setMobileNav(false)}><X/></button></div>
      <div className="workspace-label">WORKSPACE</div>
      <nav>{nav.map(([name,Icon])=><button key={name} className={`nav-item ${active===name?'selected':''}`} onClick={()=>{setActive(name);setMobileNav(false)}}><Icon size={18}/>{name}{name==='Alerts & Analytics'&&<i>{alerts.length}</i>}</button>)}</nav>
      <div className="sidebar-bottom"><div className="status-dot"></div><div><b>System operational</b><span>Monitoring services active</span></div></div>
      <div className="sidebar-foot">ECOPULSE PLATFORM <span>v1.0.0 · HACKATHON MVP</span></div>
    </aside>
    {mobileNav&&<div className="scrim" onClick={()=>setMobileNav(false)}/>}
    <main className="main">
      <header className="topbar"><div className="top-left"><button className="menu-btn" onClick={()=>setMobileNav(true)}><Menu/></button><div><div className="crumb">Workspace <span>/</span> {active}</div><div className="page-title">{active}</div></div></div><div className="top-actions"><div className="location-pill"><MapPin size={15}/> Bengaluru, India</div><button className="icon-btn" onClick={refresh} title="Refresh data"><RefreshCw size={17} className={loading?'spin':''}/></button><button className="primary-btn" onClick={()=>setShowForm(true)}><Plus size={17}/> Report hazard</button></div></header>
      <div className="content">
        <section className="welcome-row"><div><div className="eyebrow"><span className="pulse"></span> ENVIRONMENTAL OVERVIEW</div><h1>Know the air. <em>Protect tomorrow.</em></h1><p>Environmental signals, local risks, and community intelligence in one place.</p></div><div className="updated"> <span>LAST UPDATED</span><b>{new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'})}</b></div></section>
        <div className="source-banner"><span className="source-tag">{data.source_mode||'DEMO'} MODE</span><span>{data.disclaimer||'Demo readings are illustrative. Connect verified data sources before operational use.'}</span></div>
        {active==='Overview'||active==='Live Monitoring'?<>
          <div className="section-head"><div><h2>Environmental conditions</h2><p>Latest available readings for the selected monitoring region</p></div><span className="live-label"><span/> {data.weather_source?'WEATHER LIVE · AQ DEMO':'DEMO FEED'}</span></div>
          <div className="metrics-grid">
            <Metric icon={Gauge} label="Air Quality Index" value={data.aqi} unit=" AQI" sub="Moderate · illustrative index" tone="amber"/>
            <Metric icon={Wind} label="PM 2.5" value={data.pm25} unit=" µg/m³" sub="Fine particulate matter" />
            <Metric icon={CloudSun} label="Temperature" value={data.temperature_c} unit=" °C" sub="Current air temperature" tone="orange"/>
            <Metric icon={Droplets} label="Humidity" value={data.humidity} unit="%" sub={`Wind ${data.wind_kmh} km/h`} tone="blue"/>
          </div>
          <div className="overview-grid">
            <div className="card risk-card"><div className="card-heading"><div><h3>Environmental risk index</h3><p>Combined indicator · heuristic v1</p></div><span className={`level-pill ${risk.level?.toLowerCase()}`}>{risk.level}</span></div>
              <div className="risk-content"><div className="risk-gauge"><div className="gauge-inner"><strong>{risk.score}</strong><span>RISK SCORE</span></div></div><div className="risk-explain"><b>{risk.level==='HIGH'?'Elevated risk detected':risk.level==='LOW'?'Lower risk detected':'Moderate conditions detected'}</b><p>{risk.recommendation}</p><div className="risk-legend"><span><i className="low"/>Low 0–39</span><span><i className="moderate"/>Moderate 40–69</span><span><i className="high"/>High 70–100</span></div></div></div>
              <div className="component-bars">{Object.entries(risk.components||{}).map(([k,v])=><div className="bar-row" key={k}><span>{k.replace('_',' ')}</span><div><i style={{width:`${v}%`}}/></div><b>{v}</b></div>)}</div>
            </div>
            <div className="card trend-card"><div className="card-heading"><div><h3>Air quality trend</h3><p>Illustrative hourly signal</p></div><span className="trend-chip">LAST 7 HOURS</span></div><div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><AreaChart data={trend}><defs><linearGradient id="fillAqi" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#47d6a3" stopOpacity={.28}/><stop offset="100%" stopColor="#47d6a3" stopOpacity={0}/></linearGradient></defs><XAxis dataKey="t" tickLine={false} axisLine={false} tick={{fill:'#819691',fontSize:11}}/><YAxis hide domain={[0,120]}/><Tooltip contentStyle={{background:'#102522',border:'1px solid #29443e',borderRadius:10,color:'#eaf5f1'}}/><Area type="monotone" dataKey="v" stroke="#47d6a3" strokeWidth={2.5} fill="url(#fillAqi)"/></AreaChart></ResponsiveContainer></div><div className="chart-foot"><span><i/> AQI trend (demo)</span><b>Hourly sample</b></div></div>
          </div>
        </>:null}
        {active==='Risk Map'&&<div className="card map-card"><div className="card-heading"><div><h3>Hyperlocal risk map</h3><p>Illustrative monitoring zones around Bengaluru</p></div><span className="trend-chip">4 DEMO ZONES</span></div><MapContainer center={[12.9716,77.5946]} zoom={12} scrollWheelZoom={true} style={{height:'540px',width:'100%',borderRadius:14}}><TileLayer attribution='&copy; OpenStreetMap contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>{initialPins.map(p=><CircleMarker key={p.name} center={[p.lat,p.lng]} radius={11} pathOptions={{color:p.level==='HIGH'?'#ff786d':p.level==='MODERATE'?'#f3bd65':'#47d6a3',fillOpacity:.55}}><Popup><b>{p.name}</b><br/>{p.level} RISK · {p.desc}</Popup></CircleMarker>)}</MapContainer><div className="map-legend"><span><i className="low"/>Low risk</span><span><i className="moderate"/>Moderate risk</span><span><i className="high"/>High risk</span><small>Demo locations, not verified sensor stations.</small></div></div>}
        {active==='AI Predictions'&&<div className="card prediction-card"><div className="card-heading"><div><h3>Risk intelligence</h3><p>Explainable rules-based analysis for the current sample</p></div><ShieldCheck color="#47d6a3"/></div><div className="prediction-main"><div className="prediction-score">{risk.score}<small>/100</small></div><div><span className={`level-pill ${risk.level?.toLowerCase()}`}>{risk.level} RISK</span><h2>{risk.recommendation}</h2><p>Score combines air-quality, heat and particulate indicators. It is a heuristic, not a trained predictive model.</p></div></div><div className="prediction-note"><AlertTriangle size={18}/> To enable genuine forecasting, collect timestamped station data, train on historical events, and validate precision/recall before describing outputs as predictions.</div></div>}
        {active==='Citizen Reports'&&<div className="card reports-card"><div className="card-heading"><div><h3>Community hazard reports</h3><p>Locally submitted environmental observations</p></div><button className="primary-btn" onClick={()=>setShowForm(true)}><Plus size={16}/> New report</button></div><ReportList reports={reports}/></div>}
        {active==='Alerts & Analytics'&&<div className="alerts-grid">{alerts.map(a=><div className="card alert-card" key={a.id}><div className="alert-top"><span className={`alert-symbol ${a.level.toLowerCase()}`}><AlertTriangle/></span><span className={`level-pill ${a.level.toLowerCase()}`}>{a.level}</span></div><h3>{a.title}</h3><p>{a.detail}</p><div className="alert-meta"><span><MapPin size={13}/>{a.area}</span><span>{a.time}</span></div><small>{a.source_mode} SIGNAL</small></div>)}</div>}
        {(active==='Overview'||active==='Alerts & Analytics')&&<section className="bottom-grid"><div className="card recent-card"><div className="card-heading"><div><h3>Recent community reports</h3><p>Latest observations submitted by residents</p></div><button className="text-btn" onClick={()=>setActive('Citizen Reports')}>View all →</button></div><ReportList reports={reports.slice(0,3)}/></div><div className="card action-card"><div className="action-icon"><ShieldCheck/></div><h3>Turn signals into action</h3><p>Community observations help reveal local blind spots that city-wide sensors may miss.</p><button className="outline-btn" onClick={()=>setShowForm(true)}>Submit a local observation <Plus size={15}/></button></div></section>}
        <footer>ECOPULSE · ENVIRONMENTAL INTELLIGENCE <span>Decision support only · Follow official local advisories</span></footer>
      </div>
    </main>
    {showForm&&<div className="modal-backdrop" onClick={()=>setShowForm(false)}><div className="modal card" onClick={e=>e.stopPropagation()}><div className="modal-head"><div><h2>Report an environmental hazard</h2><p>Help your community identify hyperlocal risks.</p></div><button className="icon-btn" onClick={()=>setShowForm(false)}><X/></button></div><form onSubmit={submit}><label>Hazard category<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})}>{['Waste burning','Smoke','Stagnant water','Dust','Other'].map(x=><option>{x}</option>)}</select></label><label>Description<textarea required minLength="8" maxLength="600" placeholder="Describe what you observed, when it started, and nearby landmarks..." value={form.description} onChange={e=>setForm({...form,description:e.target.value})}/></label><div className="form-two"><label>Latitude<input required type="number" step="any" value={form.latitude} onChange={e=>setForm({...form,latitude:e.target.value})}/></label><label>Longitude<input required type="number" step="any" value={form.longitude} onChange={e=>setForm({...form,longitude:e.target.value})}/></label></div><label>Severity<select value={form.severity} onChange={e=>setForm({...form,severity:e.target.value})}><option>LOW</option><option>MEDIUM</option><option>HIGH</option></select></label><div className="form-note">Please do not approach hazards to collect evidence. Reports are community observations and require verification.</div><button className="primary-btn submit-btn" type="submit">Submit report <Plus size={16}/></button></form></div></div>}
    {toast&&<div className="toast">{toast}</div>}
  </div>
}
function ReportList({reports}){
  if(!reports.length)return <div className="empty-state"><Flame size={22}/><b>No community reports yet</b><span>Submitted observations will appear here.</span></div>
  return <div className="report-list">{reports.map(r=><div className="report-row" key={r.id}><div className="report-icon"><Flame size={17}/></div><div className="report-info"><b>{r.category}</b><span>{r.description}</span><small>{Number(r.latitude).toFixed(3)}, {Number(r.longitude).toFixed(3)} · {new Date(r.created_at).toLocaleString()}</small></div><span className={`level-pill ${r.severity.toLowerCase()}`}>{r.severity}</span></div>)}</div>
}
export default App
