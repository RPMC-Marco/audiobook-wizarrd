import { useContext, useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Award, CheckCircle2, Info, Loader2, Search, Sparkles, Star, X } from 'lucide-react'
import { api, fmtDate, fmtRuntime, fmtSeriesSize, langList, langName, langWord, useData, type Lang as ContentLang } from '../api'
import { Cover, Empty, ErrorBox, GRID, LangTag, Page, SkeletonGrid, Tabs, tell } from '../ui'
import { FilterButton, FilterGroup } from '../FilterButton'
import { WatchButton } from '../Watch'
import { audibleUrl, useFeature, useLangs } from '../session'
import { DiscoverToReadButton, ToReadAsins } from '../ToRead'
import { levelWord, SampleButton, VoiceFace } from '../Voice'
import { locale, t } from '../i18n'

interface Item {
  asin: string; lang: string; title: string; author: string; narrator: string; series: string | null; sequence: string | null
  release_date: string | null; runtime_min: number | null; cover_url: string | null; rating: number | null; ratings: number | null
  in_library: boolean; series_id: number | null; watched: boolean; present?: boolean; heard?: boolean
  fit_genres?: string[]; fits?: boolean; because?: string[]; because_complete?: string[]; matches?: number
  peer?: boolean; author_known?: boolean; narrator_known?: string[]
  tags?: string[]; fit_tags?: string[]; series_books?: number | null; series_min?: number | null; explore?: boolean
  voices?: string[]
  award?: 'won' | 'nominated'
}
interface AuthorSeries { series_asin: string; series_title: string; lang: string; book_count: number; series_min?: number | null; cover_url: string | null; author: string; watched: boolean }

/** Register kommen aus der Adresse: /entdecken, /entdecken/autoren, /entdecken/sprecher, /entdecken/toplisten. */
type Tab = 'foryou' | 'authors' | 'voices' | 'top'

/** Schon vorhanden: im Bestand oder (bei «Für dich») als Serie oder andere Ausgabe schon in ABW. */
const known = (i: Item) => i.in_library || !!i.present

/** Was ausgeblendet wird. Standard: Vorhandenes zeigen, fertig Gehörtes ausblenden.
 *  Titel auf der eigenen Wiedergabeliste standardmässig ausblenden. */
interface Hide { known: boolean; heard: boolean; toread: boolean; minRating: number; byRating: boolean }
type HideProps = { hide: Hide; setHide: (v: Hide) => void }
const HIDE: Hide = { known: false, heard: true, toread: true, minRating: 0, byRating: false }
const visible = (hide: Hide, listed: Set<string>) => (i: Item) =>
  !(hide.known && known(i)) && !(hide.heard && i.heard) && !(hide.toread && listed.has(i.asin))
  && (!hide.minRating || (i.rating ?? 0) >= hide.minRating)
/** Unter so vielen Stimmen sagt eine Wertung wenig: eine einzige mit fünf Sternen stünde sonst zuoberst. */
const MIN_VOTES = 20
/** Nach Audible-Wertung sortieren, wenn gewählt; Titel mit wenigen Stimmen danach, ohne Wertung ans Ende (stabile Sortierung). */
const ranked = (hide: Hide, list: Item[]) => {
  if (!hide.byRating) return list
  const solid = (i: Item) => Number((i.ratings ?? 0) >= MIN_VOTES)
  return [...list].sort((a, b) => solid(b) - solid(a) || (b.rating ?? 0) - (a.rating ?? 0))
}
const RATING_STEPS = [0, 4, 4.5]

/** Gemeinsame Schalter für Vorschläge, Toplisten und Suche. */
function HideKnown({ hide, setHide }: HideProps) {
  const box = (key: 'known' | 'heard' | 'toread', label: string) => (
    <label className="flex min-h-10 items-center gap-3 text-sm">
      <input type="checkbox" checked={hide[key]} onChange={e => setHide({ ...hide, [key]: e.target.checked })} className="h-4 w-4 accent-[var(--accent)]" />
      {label}
    </label>
  )
  return <>{box('heard', t('Gehörte Titel'))}{box('known', t('Vorhandene Titel'))}{box('toread', t('Titel auf deinen Listen'))}</>
}

/** Mindestwertung bei Audible und Sortieren nach Wertung. */
function RatingFilter({ hide, setHide }: HideProps) {
  return (
    <>
      <div className="flex gap-1 rounded-lg border border-line bg-bg p-1" role="group" aria-label={t('Audible-Wertung mindestens')}>
        {RATING_STEPS.map(v => (
          <button key={v} type="button" onClick={() => setHide({ ...hide, minRating: v })} aria-pressed={hide.minRating === v}
            className={`min-h-9 flex-1 rounded-md px-3 text-sm font-medium ${hide.minRating === v ? 'bg-surface-2 text-text' : 'text-muted hover:text-text'}`}>
            {v ? t('ab ★ {{v0}}', { v0: v.toLocaleString(locale()) }) : t('Alle')}
          </button>
        ))}
      </div>
      <label className="flex min-h-10 items-center gap-3 text-sm">
        <input type="checkbox" checked={hide.byRating} onChange={e => setHide({ ...hide, byRating: e.target.checked })} className="h-4 w-4 accent-[var(--accent)]" />
        <span>{t('Nach Audible-Wertung sortieren')}<span className="block text-xs text-muted">{t('Titel mit weniger als {{v0}} Stimmen stehen danach', { v0: MIN_VOTES })}</span></span>
      </label>
    </>
  )
}

/** Persönliche Einstellung: beim Hinzufügen der Serie folgen, also bei neuen Bänden benachrichtigt werden. */
function FollowOnAdd() {
  const { data } = useData<{ follow_on_add: boolean }>('/me')
  const [on, setOn] = useState<boolean | null>(null)
  const value = on ?? data?.follow_on_add ?? true
  const change = async (v: boolean) => {
    setOn(v)
    try { await api('/me/prefs', { method: 'POST', body: JSON.stringify({ follow_on_add: v }) }) } catch (e) { setOn(!v); await tell((e as Error).message) }
  }
  return (
    <label className="flex min-h-10 items-center gap-3 text-sm" title={t('Folgen heisst: Du wirst bei neuen Bänden der Serie benachrichtigt')}>
      <input type="checkbox" checked={value} disabled={!data} onChange={e => change(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
      {t('Beim Hinzufügen der Serie folgen')}
    </label>
  )
}

const ALL_KNOWN = <Empty title={t('Alles ausgeblendet')} text={t('Unter «Filter» stellst du ein, was ausgeblendet wird.')} />

/** Karte eines Vorschlags. `asSeries`: eine Serie erscheint als Serie mit Bandzahl. */
function ItemCard({ i, asSeries = false, sample = false }: { i: Item; asSeries?: boolean; sample?: boolean }) {
  const series = asSeries && !!i.series
  const productUrl = audibleUrl(i.lang, i.asin)
  return (
    <li className="flex flex-col overflow-hidden rounded-xl border border-line bg-surface">
      <div className="relative">
        <Cover src={i.cover_url} alt={i.title} />
        {(known(i) || i.heard) && (
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-full bg-black/80 px-2.5 py-1 text-xs font-semibold" style={{ color: 'var(--ok)' }}>
            <CheckCircle2 size={13} aria-hidden />{i.heard ? t('Gehört') : i.in_library ? t('Im Bestand') : t('Schon in ABW')}
          </span>
        )}
        {i.explore && !(known(i) || i.heard) && (
          <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-full bg-black/80 px-2.5 py-1 text-xs font-semibold" style={{ color: 'var(--info)' }}>
            <Sparkles size={13} aria-hidden />{t('Mal was anderes')}
          </span>
        )}
      </div>
      <div className="flex flex-1 flex-col gap-1.5 p-3">
        {series ? (
          <>
            {i.series_id
              ? <Link to={`/serie/${i.series_id}`} className="line-clamp-2 text-sm font-semibold leading-snug hover:text-accent">{i.series}</Link>
              : <a href={productUrl} target="_blank" rel="noreferrer" className="line-clamp-2 text-sm font-semibold leading-snug hover:text-accent">{i.series}</a>}
            <p className="truncate text-xs text-muted">{i.author}</p>
            {(i.series_books || i.series_min) ? <p className="tabular text-xs text-muted">{fmtSeriesSize(i.series_books, i.series_min)}</p> : null}
          </>
        ) : (
          <>
            <a href={productUrl} target="_blank" rel="noreferrer"
              className="line-clamp-2 text-sm font-semibold leading-snug hover:text-accent">{i.title}</a>
            <p className="truncate text-xs text-muted">{i.author}</p>
          </>
        )}
        {i.series && !series && (
          i.series_id
            ? <Link to={`/serie/${i.series_id}`} className="truncate text-xs text-accent hover:underline">{i.series}{i.sequence ? t(', Band {{v0}}', { v0: i.sequence }) : ''}</Link>
            : <p className="truncate text-xs text-muted">{i.series}{i.sequence ? t(', Band {{v0}}', { v0: i.sequence }) : ''}</p>
        )}
        {i.award && (
          <p className="flex items-center gap-1 text-xs text-muted" style={i.award === 'won' ? { color: 'var(--warn)' } : undefined}>
            <Award size={12} aria-hidden />{i.award === 'won' ? t('Gewonnen') : t('Nominiert')}
          </p>
        )}
        {i.voices && <p className="line-clamp-2 text-xs text-voice">{t('Mit {{v0}}', { v0: i.voices.join(', ') })}</p>}
        {i.because && i.because.length > 0 && (
          <p className="line-clamp-1 text-xs text-muted" title={i.because.join(', ')}>{t('Ähnlich wie')}{' '}{i.because.map(b => i.because_complete?.includes(b) ? t('{{v0}} (ganz gehört)', { v0: b }) : b).join(', ')}</p>
        )}
        {!i.because?.length && (i.peer || i.author_known || (i.narrator_known && i.narrator_known.length > 0)) && (
          <p className="line-clamp-1 text-xs text-muted">
            {[i.peer && t('Hören andere hier mit ähnlichem Geschmack'), i.author_known && t('Autor kennst du'),
              i.narrator_known && i.narrator_known.length > 0 && t('Sprecher kennst du: {{v0}}', { v0: i.narrator_known.join(', ') })].filter(Boolean).join(' · ')}
          </p>
        )}
        {i.tags && i.tags.length > 0 && (
          <p className="flex flex-wrap gap-1">
            {i.tags.slice(0, 2).map(tx => (
              <span key={tx} className={`rounded-full border px-2 py-0.5 text-[0.6875rem] ${i.fit_tags?.includes(tx) ? 'border-accent text-accent' : 'border-line text-muted'}`}>{tx}</span>
            ))}
          </p>
        )}
        {!i.because && i.fits && i.fit_genres && i.fit_genres.length > 0 && (
          <p className="truncate text-xs" style={{ color: 'var(--accent)' }}>{t('Passt zu dir:')}{' '}{i.fit_genres.slice(0, 2).join(', ')}</p>
        )}
        <p className="flex flex-wrap items-center gap-x-2 text-xs text-faint">
          {i.lang && <LangTag lang={i.lang} />}
          {i.rating && (
            <span className="inline-flex items-center gap-1 text-muted" title={i.ratings ? t('Audible: {{v0}} Bewertungen', { v0: i.ratings.toLocaleString(locale()) }) : undefined}>
              <Star size={12} aria-hidden style={{ color: 'var(--warn)' }} />{i.rating.toLocaleString(locale())}
              {i.ratings ? <span className="text-faint">({i.ratings.toLocaleString(locale())})</span> : null}
            </span>
          )}
          {series ? <span>{t('Serie')}</span> : <><span>{fmtRuntime(i.runtime_min)}</span><span>{fmtDate(i.release_date)}</span></>}
        </p>
        <div className="mt-auto flex flex-col gap-1.5 pt-1">
          {sample && <SampleButton asin={i.asin} lang={i.lang} title={i.title} />}
          {/* «Schon in ABW» braucht kein «Hinzufügen»; selbst Hinzugefügtes behält den Knopf zum Zurücknehmen. */}
          {!i.in_library && (!i.present || i.watched) && <WatchButton watched={i.watched} item={{ asin: i.asin, lang: i.lang, title: i.title, author: i.author, series: i.series, cover_url: i.cover_url }} />}
          <DiscoverToReadButton item={{ asin: i.asin, lang: i.lang, title: i.title, author: i.author, series: i.series, cover_url: i.cover_url }} />
        </div>
      </div>
    </li>
  )
}

type Kind = 'bestseller' | 'gehoert' | 'neu' | 'jahr' | 'audie' | 'goodreads'
/** Bestenlisten mit Jahr und Kategorie. */
const AWARDS: Kind[] = ['jahr', 'audie', 'goodreads']
/** Diese Listen gibt es nur für englische Titel; Meistgehörtes zeigt Audible auf audible.de und audible.fr nicht. */
const ENGLISH: Kind[] = ['gehoert', ...AWARDS]
interface Chart { items: Item[]; categories: { key: string; name: string }[]; category: string; years: number[]; year: number | null; fallback: boolean }

type Lang = 'all' | ContentLang

/** Eine Topliste mit Auswahl von Genre und Jahr. Die Genres kommen aus dem Store der Sprache, darum wählt jede Sprache für sich. */
function ChartList({ kind, lang, title, hide, mine }: { kind: Kind; lang: ContentLang; title?: string; hide: Hide; mine: boolean }) {
  const [cat, setCat] = useState('')
  const [year, setYear] = useState<number | null>(null)
  const { data, error, loading, reload } = useData<Chart>(`/discover/charts?kind=${kind}&lang=${lang}&cat=${encodeURIComponent(cat)}${year ? `&year=${year}` : ''}`, 0, true)
  // Beim Wechsel bleibt die Auswahl stehen, während die neue Liste lädt
  const [shape, setShape] = useState<Chart | null>(null)
  if (data && data !== shape) setShape(data)
  const listed = useContext(ToReadAsins).hide
  const items = data?.items ?? []
  const shown = items.filter(visible(hide, listed))
  // Nur bei Neuem zählt der Geschmack mit; Bestseller und Preise behalten ihre Reihenfolge
  const list = ranked(hide, mine && kind === 'neu' ? [...shown].sort((a, b) => Number(!a.fits) - Number(!b.fits)) : shown)
  const select = 'h-10 min-w-0 max-w-full rounded-lg border border-line bg-surface px-3 text-sm'
  return (
    <>
      {(title || shape) && (
        <div className="mb-3 flex flex-wrap items-center gap-2">
          {title && <h2 className="mr-2 text-lg font-semibold">{title}</h2>}
          {shape && shape.categories.length > 1 && (
            <select className={select} aria-label={AWARDS.includes(kind) ? t('Kategorie') : t('Genre')} onChange={e => setCat(e.target.value)}
              value={data || !shape.categories.some(c => c.key === cat) ? shape.category : cat}>
              {shape.categories.map(c => <option key={c.key} value={c.key}>{c.name || (kind === 'audie' ? t('Alle Gewinner') : t('Alle Genres'))}</option>)}
            </select>
          )}
          {shape && shape.years.length > 0 && (
            <select className={select} aria-label={t('Jahr')} value={year ?? shape.year ?? ''} onChange={e => setYear(Number(e.target.value))}>
              {shape.years.map(y => <option key={y} value={y}>{y}</option>)}
            </select>
          )}
        </div>
      )}
      {data?.fallback && <p className="mb-3 text-sm text-muted">{t('Audibles eigene Liste ist gerade nicht erreichbar. Hier stehen ersatzweise gefragte Titel mit mindestens {{v0}} Stimmen.', { v0: MIN_VOTES })}</p>}
      {error && !data ? <ErrorBox message={error} onRetry={reload} />
        : loading && !data ? <SkeletonGrid />
        : items.length === 0 ? <Empty title={t('Keine Liste vorhanden')} text={t('Zu dieser Auswahl gibt es keine Liste, oder Audible führt keinen der Titel.')} />
        : list.length === 0 ? ALL_KNOWN
        : <ul className={GRID}>{list.map(i => <ItemCard key={i.asin} i={i} />)}</ul>}
    </>
  )
}

/** Woher die Liste kommt, in einem Satz. */
const ABOUT: Record<Kind, string> = {
  bestseller: t('Meistverkauft bei Audible'),
  gehoert: t('Meistgehört bei Audible'),
  neu: t('Gefragte Titel der letzten 60 Tage, neueste zuerst'),
  jahr: t('Die besten Hörbücher des Jahres, ausgewählt von der Audible-Redaktion'),
  audie: t('Die Hörbuchpreise der amerikanischen Hörbuchverlage'),
  goodreads: t('Von den Lesern bei Goodreads gewählt, nach Stimmen'),
}

/** Bestseller, Meistgehörtes, Neues und Bestenlisten. Die Sprache kommt vom Schalter oben; bei «Beide» oder «Alle» stehen
 *  die Listen untereinander. */
function Toplists({ lang, hide, mine }: { lang: Lang; hide: Hide; mine: boolean }) {
  const [chosen, setKind] = useState<Kind>('bestseller')
  const all = useLangs()
  const langs = lang === 'all' ? all : [lang]
  const english = langs.includes('en')
  const kind = !english && ENGLISH.includes(chosen) ? 'bestseller' : chosen
  const only = ENGLISH.includes(kind)
  const items: { key: Kind; label: string }[] = [
    { key: 'bestseller', label: t('Bestseller') }, { key: 'neu', label: t('Neu erschienen') }]
  if (english) items.push({ key: 'gehoert', label: t('Meistgehört') }, { key: 'jahr', label: t('Beste des Jahres') }, { key: 'audie', label: 'Audie Awards' }, { key: 'goodreads', label: 'Goodreads Choice' })
  return (
    <>
      <Tabs label={t('Toplisten')} value={kind} onChange={setKind} items={items} />
      <p className="mb-4 text-sm text-muted">{ABOUT[kind]}{only && all.length > 1 ? ` · ${t('nur englische Titel')}` : ''}</p>
      {(only ? ['en' as ContentLang] : langs).map((l, i) => (
        <section key={kind + l} className={i > 0 ? 'mt-10' : ''}>
          <ChartList kind={kind} lang={l} title={!only && langs.length > 1 ? langName(l) : undefined} hide={hide} mine={mine} />
        </section>
      ))}
    </>
  )
}

/** Vorschläge in der oben gewählten Sprache (der Sprachschalter gilt auch hier). */
function ForYou({ lang, hide }: { lang: Lang; hide: Hide }) {
  const { data, error, loading, reload } = useData<{ based_on: number; rated: number; tag_profile: { tag: string; share: number }[]; items: Item[] }>('/discover/foryou', 0, true)
  const ratings = useFeature('ratings')
  const { data: count } = useData<{ open: number }>(ratings ? '/ratings/count' : null)
  const listed = useContext(ToReadAsins).hide
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (loading && !data) return (
    <>
      <p className="mb-3 flex items-center gap-2 text-sm text-muted"><Loader2 size={14} aria-hidden className="animate-spin" />{t('Sucht ähnliche Titel bei Audible …')}</p>
      <SkeletonGrid />
    </>
  )
  if (!data?.based_on) return <Empty title={t('Noch nichts gehört')} text={t('Die Vorschläge entstehen aus den Büchern, die du in Audiobookshelf gehört hast. Ein einzelnes angefangenes Buch reicht noch nicht: Sobald du ein Buch fertig gehört hast, erscheinen sie hier.')} />
  const inLang = data.items.filter(i => lang === 'all' || i.lang === lang)
  const list = ranked(hide, inLang.filter(visible(hide, listed)))
  return (
    <>
      {count && count.open > 0 && (
        <Link to="/bewertungen" className="mb-3 flex items-center gap-3 rounded-xl border border-line bg-surface px-4 py-2.5 text-sm hover:border-accent">
          <Star size={18} aria-hidden style={{ color: 'var(--warn)' }} className="shrink-0" />
          <span className="flex-1">{t('{{v0}} gehörte Bücher bewerten', { v0: count.open })}</span>
          <span className="shrink-0 font-medium text-accent">{t('Bewerten')}</span>
        </Link>
      )}
      <details className="mb-4 text-sm text-muted">
        <summary className="inline-flex min-h-9 cursor-pointer list-none items-center gap-1.5 hover:text-text [&::-webkit-details-marker]:hidden">
          <Info size={15} aria-hidden />{t('Wie entstehen die Vorschläge?')}
        </summary>
        <p className="mt-1">{t('Serien und Einzelbücher, die Audible zu')}{' '}{data.based_on} {t('von dir gehörten Serien und Büchern vorschlägt. Je mehr Bände du von einer Serie gehört hast, desto stärker zählt sie; ganz gehörte und gut bewertete Serien zählen am meisten, abgebrochene und schlecht bewertete drücken Ähnliches nach unten. Dazu kommen Unterarten wie LitRPG oder Isekai, was andere hier mit ähnlichem Geschmack gehört haben, bekannte Autoren und Sprecher, längere Serien und die Audible-Bewertung.')}</p>
        {data.tag_profile?.length > 0 && (
          <p className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
            <span>{t('Dein Profil:')}</span>
            {data.tag_profile.map(tx => <span key={tx.tag} className="rounded-full border border-line px-2 py-0.5">{tx.tag} <span className="tabular text-faint">{Math.round(tx.share * 100)} %</span></span>)}
          </p>
        )}
      </details>
      {inLang.length === 0 ? <Empty title={lang === 'all' ? t('Noch keine Vorschläge') : t('Keine Vorschläge auf {{v0}}', { v0: langWord(lang) })} text={t('Vorschläge entstehen nur aus Büchern, die du in dieser Sprache gehört hast. Wähle unter «Filter» eine andere Sprache.')} />
        : list.length === 0 ? ALL_KNOWN
        : <ul className={GRID}>{list.map(i => <ItemCard key={i.asin + i.lang} i={i} asSeries />)}</ul>}
    </>
  )
}

interface PopularVoice { name: string; stars: number; books: number; items: Item[] }

/** Noch nicht begonnene Titel mit den Stimmen, die man selbst gut bewertet hat. */
function FromVoices({ lang, hide }: { lang: Lang; hide: Hide }) {
  const { data, error, loading, reload } = useData<{ voices: PopularVoice[]; ensembles: Item[] }>('/discover/narrators', 0, true)
  const listed = useContext(ToReadAsins).hide
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (loading && !data) return (
    <>
      <p className="mb-3 flex items-center gap-2 text-sm text-muted"><Loader2 size={14} aria-hidden className="animate-spin" />{t('Sucht Titel mit deinen Lieblingsstimmen …')}</p>
      <SkeletonGrid />
    </>
  )
  if (!data?.voices.length && !data?.ensembles.length) return <Empty title={t('Noch keine Lieblingsstimmen')} text={t('Bewerte Sprecher unter «Ich», «Sprecher». Ab «Höre ich gern» erscheinen hier ihre Titel.')}
    action={<Link to="/bewertungen/sprecher" className="font-medium text-accent hover:underline">{t('Sprecher bewerten')}</Link>} />
  const pick = (items: Item[]) => ranked(hide, items.filter(i => lang === 'all' || i.lang === lang).filter(visible(hide, listed)))
  const voices = data.voices.map(v => ({ ...v, items: pick(v.items) })).filter(v => v.items.length)
  const ensembles = pick(data.ensembles)
  if (!voices.length && !ensembles.length) return ALL_KNOWN
  const grid = (items: Item[]) => <ul className={GRID}>{items.map(i => <ItemCard key={i.asin + i.lang} i={i} asSeries sample />)}</ul>
  return (
    <div className="flex flex-col gap-8">
      {voices.map(v => (
        <section key={v.name}>
          <h2 className="mb-3 flex items-center gap-3 text-lg font-semibold"><VoiceFace name={v.name} /><span>{v.name}<span className="block text-xs font-normal text-voice">{levelWord(v.stars)}</span></span></h2>
          {grid(v.items)}
        </section>
      ))}
      {ensembles.length > 0 && (
        <section>
          <h2 className="mb-3 text-lg font-semibold">{t('Hörspiele und Ensembles mit deinen Stimmen')}</h2>
          {grid(ensembles)}
        </section>
      )}
    </div>
  )
}

function FromAuthors({ lang }: { lang: Lang }) {
  const { data, error, loading, reload } = useData<AuthorSeries[]>('/discover/authors', 0, true)
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (loading && !data) return <SkeletonGrid />
  const list = (data ?? []).filter(s => lang === 'all' || s.lang === lang)
  if (!data?.length) return <Empty title={t('Noch keine Vorschläge')} text={t('Die Vorschläge entstehen aus dem Autorenkatalog. Die Prüfung läuft unter Verwaltung › Bibliothek erweitern, «Autorenkatalog prüfen», und braucht beim ersten Mal etwa eine halbe Stunde.')} />
  return (
    <>
      {list.length === 0 && <Empty title={lang === 'all' ? t('Noch keine Vorschläge') : t('Keine Vorschläge auf {{v0}}', { v0: langWord(lang) })} text={t('Wähle unter «Filter» eine andere Sprache.')} />}
      <ul className={GRID}>
        {list.map(s => (
          <li key={s.series_asin + s.lang} className="flex flex-col overflow-hidden rounded-xl border border-line bg-surface">
            <Cover src={s.cover_url} alt={s.series_title} />
            <div className="flex flex-1 flex-col gap-1.5 p-3">
              <p className="line-clamp-2 text-sm font-semibold leading-snug">{s.series_title}</p>
              <p className="truncate text-xs text-muted">{s.author}</p>
              <p className="flex items-center gap-2 text-xs text-muted"><LangTag lang={s.lang} /><span className="tabular">{fmtSeriesSize(s.book_count, s.series_min)}</span></p>
              <div className="mt-auto flex flex-col gap-1.5 pt-1">
                <WatchButton watched={s.watched} item={{ asin: s.series_asin, lang: s.lang, title: s.series_title, author: s.author, cover_url: s.cover_url, kind: 'series' }} />
                <DiscoverToReadButton item={{ asin: s.series_asin, lang: s.lang, title: s.series_title, author: s.author, cover_url: s.cover_url, kind: 'series' }} />
              </div>
            </div>
          </li>
        ))}
      </ul>
    </>
  )
}

/** Freie Suche im Audible-Katalog. Treffer lassen sich wie die Toplisten hinzufügen. */
function AudibleSearch({ q, lang, hide }: { q: string; lang: Lang; hide: Hide }) {
  const { data, error, loading, reload } = useData<Item[]>(`/discover/search?q=${encodeURIComponent(q)}&lang=${lang}`)
  const listed = useContext(ToReadAsins).hide
  const langs = useLangs()
  if (error && !data) return <ErrorBox message={error} onRetry={reload} />
  if (loading && !data) return <SkeletonGrid />
  if (!data?.length) return <Empty title={t('Keine Treffer bei Audible')} text={t('Zu «{{v0}}» hat Audible nichts in {{v1}} gefunden. Versuche es mit weniger Wörtern, nur dem Titel oder nur dem Autor.', { v0: q, v1: lang === 'all' ? langList(langs) : langWord(lang) })} />
  const list = ranked(hide, data.filter(visible(hide, listed)))
  return (
    <>
      <p className="mb-3 text-sm text-muted">{t('{{v0}} Treffer bei Audible', { v0: data.length })}</p>
      {list.length === 0 ? ALL_KNOWN : <ul className={GRID}>{list.map(i => <ItemCard key={i.asin + i.lang} i={i} />)}</ul>}
    </>
  )
}

const SUB: Record<Tab, string> = {
  foryou: t('Passend zu dem, was du gehört hast'),
  authors: t('Fehlende Serien deiner meistgehörten Autoren'),
  voices: t('Noch nicht gehört, gelesen von Stimmen, die du magst'),
  top: t('Bestseller, Neues und ausgezeichnete Hörbücher'),
}

export default function DiscoverPage({ tab }: { tab: Tab }) {
  // ?q=… aus einem Importlauf («Zuordnen»): gleich bei Audible suchen
  const [params] = useSearchParams()
  const [text, setText] = useState(() => params.get('q') ?? '')
  const [query, setQuery] = useState(() => (params.get('q') ?? '').trim())
  const [lang, setLang] = useState<Lang>('all')
  const langs = useLangs()
  const [hide, setHide] = useState<Hide>(HIDE)
  const [mine, setMine] = useState(true)
  const active = [lang !== 'all', hide.known, !hide.heard, !hide.toread, hide.minRating > 0, hide.byRating, tab === 'top' && !mine].filter(Boolean).length
  const resetFilters = () => { setLang('all'); setHide(HIDE); setMine(true) }
  const submit = (e: FormEvent) => { e.preventDefault(); setQuery(text.trim()) }
  const clear = () => { setText(''); setQuery('') }
  const toread = useData<string[]>('/toread/asins')
  // Filter nach dem Stand beim Laden: was man hier gerade auf die Liste setzt, bleibt bis zum nächsten Laden sichtbar
  const [atLoad, setAtLoad] = useState<Set<string> | null>(null)
  if (toread.data && !atLoad) setAtLoad(new Set(toread.data))
  return (
    <ToReadAsins.Provider value={{ asins: new Set(toread.data ?? []), hide: atLoad ?? new Set(), reload: toread.reload }}>
    <Page title={t('Entdecken')} subtitle={SUB[tab]}>
      <form onSubmit={submit} role="search" className="mb-4 flex items-center gap-2 sm:max-w-md">
        <div className="relative min-w-0 flex-1">
          <label htmlFor="audible-search" className="sr-only">{t('Audible durchsuchen')}</label>
          <Search size={16} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-faint" aria-hidden />
          <input id="audible-search" type="search" value={text} onChange={e => setText(e.target.value)} placeholder={t('Bei Audible suchen')}
            className="h-10 w-full rounded-lg border border-line bg-surface pl-9 pr-9 text-sm placeholder:text-faint [&::-webkit-search-cancel-button]:hidden" />
          {text && (
            <button type="button" onClick={clear} aria-label={t('Suche leeren')}
              className="absolute right-1 top-1/2 flex h-8 w-8 -translate-y-1/2 items-center justify-center rounded text-faint hover:text-text"><X size={15} aria-hidden /></button>
          )}
        </div>
        <button type="submit" disabled={text.trim().length < 2} aria-label={t('Bei Audible suchen')} title={t('Bei Audible suchen')}
          className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-accent text-on-accent disabled:opacity-50">
          <Search size={16} aria-hidden />
        </button>
      </form>
      {query ? (
        <>
          <button type="button" onClick={clear} className="mb-4 inline-flex min-h-9 items-center gap-1.5 text-sm text-muted hover:text-text">
            <X size={14} aria-hidden />{t('Suche schliessen')}
          </button>
          <AudibleSearch key={query + lang} q={query} lang={lang} hide={hide} />
        </>
      ) : (
        <>
          {tab === 'foryou' ? <ForYou lang={lang} hide={hide} /> : tab === 'authors' ? <FromAuthors lang={lang} /> : tab === 'voices' ? <FromVoices lang={lang} hide={hide} />
            : <Toplists lang={lang} hide={hide} mine={mine} />}
        </>
      )}
      <FilterButton active={active} onReset={resetFilters}>
        {langs.length > 1 && (
          <FilterGroup label={t('Sprache')}>
            <div className="flex gap-1 rounded-lg border border-line bg-bg p-1" role="group" aria-label={t('Sprache')}>
              {(['all', ...langs] as const).map(l => (
                <button key={l} type="button" onClick={() => setLang(l)} aria-pressed={lang === l}
                  className={`min-h-9 flex-1 rounded-md px-3 text-sm font-medium ${lang === l ? 'bg-surface-2 text-text' : 'text-muted hover:text-text'}`}>
                  {l === 'all' ? (langs.length > 2 ? t('Alle') : t('Beide')) : langName(l)}
                </button>
              ))}
            </div>
          </FilterGroup>
        )}
        <FilterGroup label={t('Ausblenden')}>
          <HideKnown hide={hide} setHide={setHide} />
        </FilterGroup>
        {tab !== 'authors' && (
          <FilterGroup label={t('Audible-Wertung')}>
            <RatingFilter hide={hide} setHide={setHide} />
          </FilterGroup>
        )}
        {tab === 'top' && !query && (
          <FilterGroup label={t('Reihenfolge')}>
            <label className="flex min-h-10 items-center gap-3 text-sm" title={t('Nach den Genres der Bücher, die du gehört hast')}>
              <input type="checkbox" checked={mine} onChange={e => setMine(e.target.checked)} className="h-4 w-4 accent-[var(--accent)]" />
              {t('Unter «Neu erschienen» Passendes zuerst')}
            </label>
          </FilterGroup>
        )}
        <FilterGroup label={t('Benachrichtigung')}>
          <FollowOnAdd />
        </FilterGroup>
      </FilterButton>
    </Page>
    </ToReadAsins.Provider>
  )
}

/** «Buch hinzufügen»: nur die Suche bei Audible, auch wenn «Entdecken» abgeschaltet ist. Blendet nichts aus. */
export function AddBookPage() {
  const [params, setParams] = useSearchParams()
  const query = (params.get('q') ?? '').trim()
  const [text, setText] = useState(query)
  const toread = useData<string[]>('/toread/asins')
  const submit = (e: FormEvent) => { e.preventDefault(); setParams(text.trim() ? { q: text.trim() } : {}, { replace: true }) }
  return (
    <ToReadAsins.Provider value={{ asins: new Set(toread.data ?? []), hide: new Set(), reload: toread.reload }}>
      <Page title={t('Buch hinzufügen')} subtitle={t('Suche bei Audible und tippe auf «Hinzufügen»: ABW nimmt das Buch auf und sucht es.')}>
        <form onSubmit={submit} role="search" className="mb-4 flex items-center gap-2 sm:max-w-md">
          <input type="search" autoFocus value={text} onChange={e => setText(e.target.value)} placeholder={t('Titel, Serie oder Autor')} aria-label={t('Audible durchsuchen')}
            className="h-11 min-w-0 flex-1 rounded-lg border border-line bg-surface px-3 text-base placeholder:text-faint" />
          <button type="submit" disabled={text.trim().length < 2} aria-label={t('Bei Audible suchen')} title={t('Bei Audible suchen')}
            className="grid h-11 w-11 shrink-0 place-items-center rounded-lg bg-accent text-on-accent disabled:opacity-50">
            <Search size={16} aria-hidden />
          </button>
        </form>
        {query.length > 1 && <AudibleSearch key={query} q={query} lang="all" hide={{ ...HIDE, heard: false, toread: false }} />}
      </Page>
    </ToReadAsins.Provider>
  )
}
