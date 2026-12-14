import { StrictMode, useLayoutEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Routes, Route, Navigate, useLocation, useParams } from 'react-router-dom'
import { Home } from './screens/Home'
import { MarketBrief } from './screens/MarketBrief'
import { RunScreen } from './screens/RunScreen'
import './styles/theme.css'
import './styles/screens.css'

function RunRoute() {
  const {id}=useParams<'id'>()
  return id ? <RunScreen key={id} id={id}/> : <Navigate replace to="/"/>
}
function BriefRoute() {
  const {id}=useParams<'id'>()
  return id ? <MarketBrief key={id} id={id}/> : <Navigate replace to="/"/>
}
function Flow(){
  const {pathname}=useLocation()
  useLayoutEffect(()=>{window.scrollTo(0,0)},[pathname])
  return <Routes>
    <Route path="/" element={<Home/>}/>
    <Route path="/runs/:id" element={<RunRoute/>}/>
    <Route path="/brief/:id" element={<BriefRoute/>}/>
    <Route path="*" element={<Navigate replace to="/"/>}/>
  </Routes>
}
createRoot(document.getElementById('root')!).render(<StrictMode><BrowserRouter future={{v7_startTransition:true,v7_relativeSplatPath:true}}><Flow/></BrowserRouter></StrictMode>)
