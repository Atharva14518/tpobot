import { useEffect, useState } from 'react'
import type { FormEvent, ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

type Profile = {
  college: string; degree: string; branch: string; graduation_year: number; cgpa: number
  active_backlogs: number | null; previous_backlogs: number | null
  preferred_roles: string[]; preferred_locations: string[]; minimum_package: number | null
}
type Preferences = { recipient: string; configured: boolean } & Record<Preference, boolean>
type Preference = 'new' | 'eligible_only' | 'potential' | 'reminders' | 'updates' | 'authentication' | 'failures'
type Agent = { enabled: boolean; interval: number; next_at: number; last_at: number | null; last_success: number | null; status: string; scanned: number; discovered: number; online: boolean; connected: boolean }
type State = { total: number; this_week: number; counts: Record<string, number>; profile: Profile; telegram: Preferences; agent: Agent; auth: { state: string; authenticated_at: number | null; expired_at: number | null; login_until: number } }
type Company = { id: number; source_url: string; created_at: number; updated_at: number; deadline: number | null; eligibility: string; reasons: string[]; data: Record<string, string | null> }
type Activity = { logs: { id: number; created_at: number; kind: string; message: string }[]; notifications: { id: number; created_at: number; state: string; kind: string; error: string | null }[] }
type Version = { version: number; created_at: number; changed: string[] }
const statusLabels: Record<string, string> = { eligible: 'Eligible', potentially_eligible: 'Potentially eligible', not_eligible: 'Not eligible', unknown: 'Unverified', authenticated: 'Verified', expired: 'Sign-in required', auth_required: 'Sign-in required', idle: 'Idle', ok: 'Last check succeeded', error: 'Check failed' }
const label = (value: string) => statusLabels[value] ?? value.replaceAll('_', ' ')
const date = (unix?: number | null) => unix ? new Date(unix * 1000).toLocaleString() : '—'
const clock = () => Date.now() / 1000
const preferences: Record<Preference, string> = {
  new: 'New company announcements', eligible_only: 'Eligible companies only',
  potential: 'Potentially eligible companies', reminders: '48- and 12-hour deadline reminders',
  updates: 'Updates to company details', authentication: 'Session expiry', failures: 'Monitoring failures',
}
const tabs = ['Overview', 'Companies', 'Agent', 'Profile', 'Telegram', 'Activity'] as const

async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch('/api' + path, { method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : `Request failed (HTTP ${response.status})`)
  }
  return response.json()
}

function Panel({ title, children }: { title: string; children: ReactNode }) {
  return <section className="panel"><h2>{title}</h2>{children}</section>
}

function App() {
  const [state, setState] = useState<State>()
  const [access, setAccess] = useState<'loading' | 'login' | 'ready'>('loading')
  const [tab, setTab] = useState<typeof tabs[number]>('Overview')
  const [notice, setNotice] = useState('')
  const [companies, setCompanies] = useState<Company[]>([])
  const [activity, setActivity] = useState<Activity>({ logs: [], notifications: [] })
  const [filter, setFilter] = useState('all')
  const [more, setMore] = useState(false)
  const [selected, setSelected] = useState<Company>()
  const [versions, setVersions] = useState<Version[]>([])
  const [busy, setBusy] = useState(false)

  async function refresh() {
    try {
      const result = await api<State>('/state')
      setState(result)
      setAccess('ready')
    } catch (error) {
      if (String(error).includes('Sign in to continue')) setAccess('login')
      else { setNotice(String(error)); setAccess(previous => previous === 'ready' ? previous : 'login') }
    }
  }
  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => void refresh(), 10000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    if (access !== 'ready') return
    const load = async () => {
      try {
        if (tab === 'Companies' || tab === 'Overview') {
          const page = await api<Company[]>('/feed')
          setCompanies(page)
          setMore(page.length === 100)
        }
        if (tab === 'Activity' || tab === 'Telegram') setActivity(await api<Activity>('/activity'))
      } catch (error) { setNotice(String(error)) }
    }
    void load()
    const timer = window.setInterval(() => void load(), 15000)
    return () => window.clearInterval(timer)
  }, [tab, access, state?.agent.last_success, state?.agent.last_at])

  async function action(work: () => Promise<unknown>, message: string) {
    setBusy(true)
    try {
      await work()
      setNotice(message)
      await refresh()
    } catch (error) { setNotice(String(error)) }
    finally { setBusy(false) }
  }
  function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    void action(() => api('/login', 'POST', { password: form.get('password') }), '')
  }

  if (access !== 'ready' || !state) {
    return <main className="login"><div className="panel">
      <Brand /><h1>Sign in</h1>
      {access === 'loading' ? <p>Connecting to TPO Sentinel…</p> : <form onSubmit={login}>
        <label>Dashboard password<input name="password" type="password" autoComplete="current-password" required /></label>
        <button className="primary" disabled={busy}>Continue</button>
      </form>}
      {notice && <p role="status" className="notice">{notice}</p>}
    </div></main>
  }

  const { agent, auth } = state
  const upcoming = companies.filter(company => company.deadline && company.deadline > clock()).sort((a, b) => (a.deadline ?? 0) - (b.deadline ?? 0))
  const visible = companies.filter(company =>
    filter === 'all' || filter === company.eligibility ||
    (filter === 'new' && company.created_at > clock() - 7 * 86400) ||
    (filter === 'deadline' && company.deadline && company.deadline > clock() && company.deadline < clock() + 48 * 3600),
  )
  const control = (command: string, interval?: number) => void action(
    () => api('/control', 'POST', { action: command, interval }),
    command === 'run' ? 'Check requested.' : 'Agent settings updated.',
  )

  return <div className="shell">
    <aside><Brand /><nav aria-label="Sections">
      {tabs.map(section => <button key={section} aria-current={tab === section ? 'page' : undefined} onClick={() => { setTab(section); setNotice('') }}>{section}</button>)}
    </nav><button className="signout" onClick={() => void action(() => api('/logout', 'POST'), '')}>Sign out</button></aside>
    <main>
      <header><div><p className="eyebrow">VISHWAKARMA INSTITUTE OF TECHNOLOGY</p><h1>{tab}</h1></div><span className={agent.online ? 'badge good' : 'badge'}>{agent.online ? 'Worker online' : 'Worker offline'}</span></header>
      {notice && <p className="notice" role="status">{notice}</p>}
      {tab === 'Overview' && <>
        <section className="hero"><span className="eyebrow">VIERP PLACEMENTS</span><h2>{agent.last_success ? 'Placement activity' : 'Connect the placement agent'}</h2>
          <p>{agent.last_success ? `Last successful check ${date(agent.last_success)}` : 'Verify your portal session to start watching for new companies.'}</p>
          <button className="primary" onClick={() => setTab('Agent')}>Agent controls</button>
        </section>
        <div className="stats">{Object.entries({
          Companies: state.total, Eligible: state.counts.eligible, 'Potentially eligible': state.counts.potentially_eligible,
          'Not eligible': state.counts.not_eligible, 'New this week': state.this_week,
        }).map(([key, value]) => <div className="panel" key={key}><p>{key}</p><strong>{value ?? 0}</strong></div>)}</div>
        <Panel title="Upcoming deadlines">{upcoming.length ? upcoming.slice(0, 5).map(item => <div className="entry" key={item.id}><span>{item.data.company_name}</span><span>{date(item.deadline)}</span></div>) : <p>No upcoming deadlines found.</p>}</Panel>
      </>}
      {tab === 'Companies' && <>
        <label className="filter">Filter
          <select value={filter} onChange={event => setFilter(event.target.value)}>{Object.entries({ all: 'All companies', ...Object.fromEntries(['eligible', 'potentially_eligible', 'not_eligible'].map(value => [value, label(value)])), new: 'New this week', deadline: 'Deadline approaching' }).map(([value, name]) => <option key={value} value={value}>{name}</option>)}</select>
        </label>
        {visible.length ? <div className="cards">{visible.map(company => <Panel key={company.id} title={company.data.company_name ?? 'Company'}>
          <span className="badge">{label(company.eligibility)}</span>
          <dl><dt>Role</dt><dd>{company.data.role ?? 'Not specified'}</dd><dt>Package</dt><dd>{company.data.ctc ?? 'Not specified'}</dd><dt>Branches</dt><dd>{company.data.eligible_branches ?? 'Not specified'}</dd><dt>Deadline</dt><dd>{company.deadline ? date(company.deadline) : [company.data.deadline_date, company.data.deadline_time].filter(Boolean).join(' ') || 'Not specified'}</dd><dt>First seen</dt><dd>{date(company.created_at)}</dd></dl>
          <div className="actions"><button onClick={() => { setSelected(company); setVersions([]); void api<Version[]>(`/feed/${company.id}/versions`).then(setVersions).catch(error => setNotice(String(error))) }}>Details</button><a href={company.source_url} target="_blank" rel="noreferrer">Open portal ↗</a></div>
        </Panel>)}</div> : <Panel title="No matching opportunities"><p>{agent.last_success ? 'Announcements will appear here when Vierp publishes them.' : 'Run a successful placement check to populate the feed.'}</p></Panel>}
        {more && <button onClick={() => void api<Company[]>(`/feed?offset=${companies.length}`).then(page => { setCompanies([...companies, ...page]); setMore(page.length === 100) }).catch(error => setNotice(String(error)))}>Load more</button>}
      </>}
      {tab === 'Agent' && <div className="cards">
        <Panel title="Monitoring"><dl><dt>State</dt><dd>{label(agent.status)}</dd><dt>Browser</dt><dd>{agent.connected ? 'Connected' : 'Disconnected'}</dd><dt>Interval</dt><dd>{agent.interval / 60} min</dd><dt>Last check</dt><dd>{date(agent.last_at)}</dd><dt>Next check</dt><dd>{agent.enabled && auth.state !== 'expired' ? date(agent.next_at) : '—'}</dd><dt>Scanned / new</dt><dd>{agent.scanned} / {agent.discovered}</dd></dl>
          <div className="actions"><button disabled={busy} className="primary" onClick={() => control(agent.enabled ? 'pause' : 'start')}>{agent.enabled ? 'Pause' : 'Start / resume'}</button><button disabled={busy} onClick={() => control('run')}>Run check now</button></div>
          <form className="actions" onSubmit={event => { event.preventDefault(); control('interval', Number(new FormData(event.currentTarget).get('minutes')) * 60) }}>
            <label>Interval in minutes<input type="number" min="1" max="1440" name="minutes" defaultValue={agent.interval / 60} required /></label><button disabled={busy}>Save interval</button>
          </form>
        </Panel>
        <Panel title="Vierp session"><dl><dt>Authentication</dt><dd>{label(auth.state)}</dd><dt>Last verified sign-in</dt><dd>{date(auth.authenticated_at)}</dd><dt>Expiry detected</dt><dd>{date(auth.expired_at)}</dd></dl>
          <p>Start a login window, connect to the worker’s desktop over the SSH tunnel, and complete the portal’s sign-in and verification. Open the placement listings to verify your session.</p>
          <div className="actions"><button disabled={busy || !agent.online} className="primary" onClick={() => control('login')}>Start manual sign-in</button>{auth.login_until > clock() && <button disabled={busy} onClick={() => control('finish_login')}>Verify session</button>}</div>
          {auth.login_until > clock() && <p><a href="vnc://127.0.0.1:5901">Open remote browser</a> · Sign-in window requested until {date(auth.login_until)}.</p>}
        </Panel>
      </div>}
      {tab === 'Profile' && <Panel title="Student profile"><ProfileForm key={JSON.stringify(state.profile)} profile={state.profile} busy={busy} save={profile => void action(() => api('/profile', 'PUT', profile), 'Student profile saved.')} /></Panel>}
      {tab === 'Telegram' && <>
        <Panel title="Telegram alerts"><p>{state.telegram.configured ? 'Bot token configured' : 'Bot token missing on the worker'}</p>
          <TelegramForm key={JSON.stringify(state.telegram)} settings={state.telegram} busy={busy} save={settings => void action(() => api('/telegram', 'PUT', settings), 'Telegram settings saved.')} />
          <button disabled={busy || !state.telegram.configured} onClick={() => void action(() => api('/telegram/test', 'POST'), 'Telegram test queued. Check delivery history.')}>Send test notification</button>
        </Panel>
        <Panel title="Notification history">{activity.notifications.length ? activity.notifications.map(item => <div className="entry" key={item.id}><span>{label(item.kind)} · {label(item.state)}{item.error && <small>{item.error}</small>}</span><time>{date(item.created_at)}</time></div>) : <p>No notifications yet.</p>}</Panel>
      </>}
      {tab === 'Activity' && <Panel title="Recent activity">{activity.logs.length ? activity.logs.map(item => <div className="entry" key={item.id}><span>{item.message}<small>{label(item.kind)}</small></span><time>{date(item.created_at)}</time></div>) : <p>No activity recorded.</p>}</Panel>}
    </main>
    {selected && <dialog open aria-labelledby="details-title"><section className="panel">
      <div className="actions justify-between"><h2 id="details-title">{selected.data.company_name}</h2><button onClick={() => setSelected(undefined)}>Close</button></div>
      <dl>{Object.entries(selected.data).filter(([, value]) => value).map(([name, value]) => <div className="contents" key={name}><dt>{label(name)}</dt><dd>{value}</dd></div>)}</dl>
      <h3>{label(selected.eligibility)}</h3><ul>{selected.reasons.map(reason => <li key={reason}>{reason}</li>)}</ul>
      <h3>Change history</h3>{versions.map(version => <p key={version.version}>{date(version.created_at)} · {version.changed.map(label).join(', ') || 'First recorded'}</p>)}
    </section></dialog>}
  </div>
}

function Brand() {
  return <div className="brand"><span aria-hidden="true">◈</span><div>TPO Sentinel<small>Placement monitor</small></div></div>
}

function ProfileForm({ profile, busy, save }: { profile: Profile; busy: boolean; save: (profile: Profile) => void }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const string = (key: string) => String(form.get(key) ?? '')
    const number = (key: string) => string(key) ? Number(string(key)) : null
    const list = (key: string) => string(key).split(',').map(value => value.trim()).filter(Boolean)
    save({ college: string('college'), degree: string('degree'), branch: string('branch'), cgpa: number('cgpa') ?? 0, graduation_year: number('graduation_year') ?? 0,
      active_backlogs: number('active_backlogs'), previous_backlogs: number('previous_backlogs'), minimum_package: number('minimum_package'),
      preferred_roles: list('preferred_roles'), preferred_locations: list('preferred_locations') })
  }
  return <form onSubmit={submit} className="settings">
    {(['college', 'degree', 'branch'] as const).map(key => <label key={key}>{label(key)}<input name={key} defaultValue={profile[key]} maxLength={200} required /></label>)}
    {(['graduation_year', 'cgpa', 'active_backlogs', 'previous_backlogs', 'minimum_package'] as const).map(key =>
      <label key={key}>{label(key)}<input name={key} type="number" min={key === 'graduation_year' ? 2000 : 0} step={key === 'cgpa' || key === 'minimum_package' ? '.01' : '1'} defaultValue={profile[key] ?? ''} required={key === 'graduation_year' || key === 'cgpa'} /></label>)}
    {(['preferred_roles', 'preferred_locations'] as const).map(key => <label key={key}>{label(key)}<input name={key} defaultValue={profile[key].join(', ')} placeholder="Separate entries with commas" /></label>)}
    <div><button className="primary" disabled={busy}>Save profile</button></div>
  </form>
}

function TelegramForm({ settings, busy, save }: { settings: Preferences; busy: boolean; save: (settings: Omit<Preferences, 'configured'>) => void }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const values = Object.fromEntries(Object.keys(preferences).map(key => [key, form.has(key)])) as Record<Preference, boolean>
    save({ ...values, recipient: String(form.get('recipient') ?? '').trim() })
  }
  return <form onSubmit={submit} className="settings">
    <label>Telegram chat ID<input name="recipient" pattern="-?[0-9]+" maxLength={21} defaultValue={settings.recipient} /></label>
    {Object.entries(preferences).map(([key, name]) => <label className="check" key={key}><input type="checkbox" name={key} defaultChecked={settings[key as Preference]} />{name}</label>)}
    <div><button className="primary" disabled={busy}>Save Telegram settings</button></div>
  </form>
}

createRoot(document.getElementById('root')!).render(<App />)
