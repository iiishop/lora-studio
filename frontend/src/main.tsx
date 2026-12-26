import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './style.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

document.addEventListener(
  'keydown',
  () => {
    document.body.dataset.keyboard = 'true'
  },
  true,
)
document.addEventListener(
  'pointerdown',
  () => {
    delete document.body.dataset.keyboard
  },
  true,
)
