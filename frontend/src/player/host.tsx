import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { init, usePlayer } from './store'
import { ConflictPrompt, FullPlayer, MiniPlayer, PopOutPlayer, RatingPrompt, usePlayerKeys, usePopOut } from './ui'
import { OfflineWizard } from './offline'
import { SleptPrompt } from './sessions'
import { AppNotifyPrompt } from '../Push'

const OPEN = 'abw-player-open'
/** Vollbild-Player von überall öffnen (Übersicht, To Read, Mini-Player). */
export const openPlayer = () => window.dispatchEvent(new Event(OPEN))

/** Mini-Player, Vollbild-Player, Bewertung nach dem Buchende und kleines Fenster für alle Seiten. */
export default function PlayerHost() {
  const { state } = usePlayer()
  const [full, setFull] = useState(false)
  const [leaving, setLeaving] = useState(false)
  // Schliessen gleitet erst hinaus, dann verschwindet der Player
  const close = () => { setLeaving(true); setTimeout(() => { setFull(false); setLeaving(false) }, 230) }
  const { pathname } = useLocation()
  const pop = usePopOut()
  useEffect(() => { init() }, [])
  useEffect(() => {
    const on = () => setFull(true)
    window.addEventListener(OPEN, on)
    return () => window.removeEventListener(OPEN, on)
  }, [])
  // Zurück-Taste (auch in der App) schliesst den Player statt die Seite zu verlassen
  useEffect(() => {
    if (!full) return
    history.pushState({ abwPlayer: true }, '')
    const back = () => close()
    window.addEventListener('popstate', back)
    return () => {
      window.removeEventListener('popstate', back)
      if (history.state?.abwPlayer) history.back()
    }
  }, [full])
  useEffect(() => { setFull(false) }, [pathname])
  usePlayerKeys(!!state.bookId)
  return (
    <>
      {!full && <MiniPlayer onOpen={() => setFull(true)} />}
      {full && state.bookId && <FullPlayer onClose={close} leaving={leaving} onPopOut={pop.supported ? pop.open : undefined} />}
      {pop.win && state.bookId && <PopOutPlayer win={pop.win} />}
      <RatingPrompt />
      <ConflictPrompt />
      <SleptPrompt />
      <OfflineWizard />
      <AppNotifyPrompt />
    </>
  )
}
