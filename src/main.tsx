import { StrictMode, useLayoutEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { Home } from './screens/Home'
import { Clarification } from './screens/Clarification'
import { Progress } from './screens/Progress'
import { MarketBrief } from './screens/MarketBrief'
import { initialScope, type Scope } from './mocks/brief'
import './styles/theme.css'
import './styles/screens.css'

function Flow(){
  const location=useLocation()
  const state=location.state as {scope?:Scope;started?:number}|null
  const [fallbackStart]=useState(Date.now)
  const scope=state?.scope ?? initialScope(location.pathname==='/clarification'?'Engineer, Texas':'Backend Engineer in Bangalore')
  useLayoutEffect(()=>{window.scrollTo(0,0)},[location.key])
  return <Routes><Route path="/" element={<Home/>}/><Route path="/clarification" element={<Clarification key={location.key} initial={scope}/>}/><Route path="/progress" element={<Progress key={location.key} scope={scope} started={state?.started??fallbackStart}/>}/><Route path="/brief" element={<MarketBrief scope={scope}/>}/><Route path="*" element={<Navigate replace to="/"/>}/></Routes>
}
createRoot(document.getElementById('root')!).render(<StrictMode><BrowserRouter future={{v7_startTransition:true,v7_relativeSplatPath:true}}><Flow/></BrowserRouter></StrictMode>)
