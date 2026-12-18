import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Calls } from './pages/Calls'
import { Compare } from './pages/Compare'
import { Evaluator } from './pages/Evaluator'
import { Experiment } from './pages/Experiment'
import { Overview } from './pages/Overview'
import { Recommendations } from './pages/Recommendations'
import { Results } from './pages/Results'
import { Review } from './pages/Review'
import { Trace } from './pages/Trace'
import './styles.css'

function useRoute() {
  const read = () => location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent)
  const [route, setRoute] = useState(read)
  useEffect(() => {
    const update = () => { setRoute(read()); window.scrollTo(0, 0) }
    addEventListener('hashchange', update)
    return () => removeEventListener('hashchange', update)
  }, [])
  return route
}

const NAV = [['', 'Overview'], ['experiment', 'Experiment'], ['results', 'Results'], ['evaluator', 'Evaluator'], ['recommendations', 'Recommendations'], ['calls', 'All calls']]
const PARENT: Record<string, string> = { run: 'calls', compare: 'calls', trace: 'calls', review: 'evaluator' }

function App() {
  const [page = '', first, second] = useRoute()
  return (
    <>
      <header className="top">
        <nav>{NAV.map(([path, label]) => (
          <a key={path} href={`#/${path}`} aria-current={(PARENT[page] ?? page) === path ? 'page' : undefined}>{label}</a>
        ))}</nav>
      </header>
      <main>
        {page === 'compare' ? <Compare a={first} b={second} />
          : page === 'experiment' ? <Experiment />
          : page === 'results' ? <Results finding={first} />
          : page === 'recommendations' ? <Recommendations />
          : page === 'evaluator' || (page === 'review' && !first) ? <Evaluator />
          : page === 'review' ? <Review item={first} />
          : page === 'calls' || page === 'run' ? <Calls runId={first} />
          : page === 'trace' ? <Trace key={first} id={first} />
          : <Overview />}
      </main>
    </>
  )
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
