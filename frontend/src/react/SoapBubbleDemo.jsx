import { useEffect, useRef, useState } from 'react'
import {
  SoapBubbleButton,
  SoapBubbleIconButton,
  SoapBubbleMaterial,
  SoapBubbleMenu,
  SoapBubbleSearch,
  SoapBubbleSlider,
  SoapBubbleToggle,
} from '../components/soap-bubble/index.ts'

/*
 * ReactDrops Bubble UI 演示。
 *
 * 材质默认值来自产品要求中的 light / dark 两套批准配置；window/glint 等
 * 光照与反射参数来自需求给出的示例。主题跟宿主一致：
 * - html[data-theme="dark"] 或系统深色 → dark（Rainbow glass）
 * - 其余 → light（Light glass）
 * 用户显式改过任一材质值时应覆盖对应字段，而不是整体换 preset。
 */
const LIGHT_MATERIAL = {
  glass: 0.95,
  iridescence: 0.5,
  filmScale: 4.85,
  oilOpacity: 1,
  oilCoverage: 0.73,
  oilEdge: 18,
  oilEdgeFade: 2.33,
  clearCenter: 0.57,
  thickness: 480,
  drainage: 0.35,
  swirl: 0.5,
  reflectivity: 1.3,
  refraction: 0.15,
  dispersion: 1,
  bevel: 14,
}

const DARK_MATERIAL = {
  glass: 0.95,
  iridescence: 2,
  filmScale: 4.85,
  oilOpacity: 1,
  oilCoverage: 1,
  oilEdge: 18,
  oilEdgeFade: 1,
  clearCenter: 0.73,
  thickness: 480,
  drainage: 0.35,
  swirl: 0.5,
  reflectivity: 1.3,
  refraction: 0.15,
  dispersion: 1,
  bevel: 14,
}

const SHOWN_LIGHTING = {
  windowLength: 1.3,
  windowMargin: 0.85,
  windowBend: 0.75,
  windowSize: 0.75,
  windowWidth: 0.8,
  windowGradient: 0.96,
  windowHead: 0.7,
  windowTail: 0.6,
  glintSize: 1.65,
  glintIntensity: 0,
  glintDistance: -0.45,
  glintHeight: 0.65,
  windowIntensity: 0.85,
  windowTwin: false,
  bottomShadeColor: '#ffffff',
}

const readTheme = () => {
  if (typeof document === 'undefined') return 'light'
  const explicit = document.documentElement.getAttribute('data-theme')
  if (explicit === 'dark' || explicit === 'light') return explicit
  return typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: dark)').matches
    ? 'dark'
    : 'light'
}

export default function SoapBubbleDemo() {
  const page = useRef(null)
  const [theme, setTheme] = useState(readTheme)
  const [wifi, setWifi] = useState(true)
  const [volume, setVolume] = useState(40)

  useEffect(() => {
    const query = matchMedia('(prefers-color-scheme: dark)')
    const read = () => setTheme(readTheme())
    const observer = new MutationObserver(read)
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    })
    query.addEventListener('change', read)
    read()
    return () => {
      observer.disconnect()
      query.removeEventListener('change', read)
    }
  }, [])

  const material = theme === 'dark' ? DARK_MATERIAL : LIGHT_MATERIAL
  const pageStyle = theme === 'dark'
    ? { background: '#0b0c10', color: '#f4f6fb' }
    : { background: '#f7f7f8', color: '#1b1d22' }

  return (
    <div ref={page} className="page soap-bubble-demo" data-theme={theme} style={pageStyle}>
      <SoapBubbleMaterial backdrop={page} {...SHOWN_LIGHTING} {...material}>
        <div style={{ display: 'grid', gap: '1em', fontSize: 28 }}>
          <header style={{ display: 'flex', gap: '0.55em' }}>
            <SoapBubbleMenu
              round
              label="•••"
              triggerLabel="More"
              items={[{ label: 'Select chats' }, { label: 'Read all' }]}
            />
            <SoapBubbleIconButton aria-label="Camera" style={{ marginLeft: 'auto' }}>📷</SoapBubbleIconButton>
            <SoapBubbleIconButton aria-label="New" tint="rgb(52 199 89)" opacity={0.92}>+</SoapBubbleIconButton>
          </header>
          <SoapBubbleSearch placeholder="Search" />
          <SoapBubbleToggle checked={wifi} onCheckedChange={setWifi} aria-label="Wi-Fi" scale={2.75} />
          <SoapBubbleSlider value={volume} onValueChange={setVolume} label="Volume" from="#0a84ff" scale={3} />
          <SoapBubbleButton>Continue</SoapBubbleButton>
        </div>
      </SoapBubbleMaterial>
    </div>
  )
}
