import type { Confidence } from '../components/ConfidenceMeter'
import type { HistogramBin } from '../components/PixelHistogram'

export const examples = ['Backend Engineer in Bangalore', 'Senior data scientist, Berlin, remote, EUR', 'Engineer, Texas']
export type Scope = { prompt: string; role: string; location: string; seniority: string; mode: string; currency: string; note: string }
export function initialScope(prompt: string): Scope {
  const texas = /texas/i.test(prompt)
  const location = texas ? 'Austin, TX' : /bangalore|bengaluru/i.test(prompt) ? 'Bengaluru' : /berlin/i.test(prompt) ? 'Berlin' : /toronto/i.test(prompt) ? 'Toronto' : prompt.match(/(?:\bin\s+|,\s*)([^,]+)/i)?.[1]?.trim() || ''
  const role = texas && /^engineer[, ]/i.test(prompt) ? 'Software' : prompt.split(/\s+in\s+|,/i)[0]?.trim() || ''
  return { prompt, location, role, seniority: /senior/i.test(prompt) ? 'Senior' : '', mode: /remote/i.test(prompt) ? 'remote' : '', currency: prompt.match(/\b(USD|EUR|INR|CAD|GBP)\b/i)?.[0]?.toUpperCase() || ({Bengaluru:'INR',Berlin:'EUR',Toronto:'CAD'}[location] ?? 'USD'), note: '' }
}

export type Brief = {
  mock: true; date: string; scope: Scope; country: string; duration: number
  postings: number; fetched: number; disclosed: number; median: number; middle: [number, number]; band: [number, number]
  bins: HistogramBin[]; summary: string; outlook: string; outlookNote: string; recommendedTitle: string
  skills: {name:string; value:number}[]; employers: {name:string; value:number}[]
  findings: {confidence:Confidence; text:string; support:number}[]
  mustHave: string[]; niceToHave: string[]; limitations: string[]
}
export function money(currency: string, value: number) {
  return new Intl.NumberFormat('en', {style:'currency',currency, maximumFractionDigits:0}).format(value) + (currency === 'INR' ? 'L' : 'k')
}
export function createBrief(input: Scope): Brief {
  const scope = {...input, role: input.role === 'Software' ? 'Software Engineer' : input.role || 'Engineer', location: input.location || 'Any location'}
  const { currency, role, location } = scope
  const unit = currency === 'INR' ? 1 : 3
  const pay = (n:number) => money(currency, n * unit)
  const dataRole = /data/i.test(role)
  const designRole = /designer/i.test(role)
  const names = designRole ? ['Figma','Prototyping','Research','Design systems','Interaction design','Accessibility','Sketch','Framer'] : dataRole ? ['Python','SQL','Statistics','Machine learning','AWS','Spark','PyTorch','R'] : ['Java','Python','Node.js','SQL','AWS','Microservices','Kubernetes','Kafka']
  const skills = names.map((name,i)=>({name,value:[58,52,41,39,37,33,24,19][i]!}))
  const employers = ['Lumen Pay','Orbit Commerce','Fable Health','Quanta Labs','Meridian Cloud','Tessera','Kestrel Systems','Palmleaf'].map((name,i)=>({name,value:[14,12,10,9,8,7,6,6][i]!}))
  return {
    mock:true,date:'2026-12-13',scope,country:({Bengaluru:'India',Berlin:'Germany',Toronto:'Canada'}[location] ?? (/TX|Texas/i.test(location) ? 'USA' : location)),
    duration:52,postings:312,fetched:438,disclosed:118,median:31*unit,middle:[24*unit,39*unit],band:[32*unit,46*unit],
    bins:[2,5,9,14,17,18,16,12,9,7,4,3,1,1,0].map((count,i)=>({from:(8+i*4)*unit,to:(12+i*4)*unit,count})),
    summary:`${role === 'Backend Engineer' ? 'Backend engineering' : role + ' hiring'} in ${location} is a deep, active market. Across 312 relevant postings, fintech and e-commerce employers lead the demand. Only 38% of postings disclose pay, but among those the median is ${pay(31)} a year, with the middle half between ${pay(24)} and ${pay(39)}. ${names[0]} and ${names[1]} dominate the skill lists. Senior candidates have options, so a band of ${pay(32)}–${pay(46)} is the realistic target.`,
    outlook:'Competitive',outlookNote:'Postings are plentiful and spread out: the top eight employers make up under a quarter of them. Expect to compete on pay and speed.',
    recommendedTitle: /^(senior|lead|staff) /i.test(role) ? role : `${scope.seniority || 'Senior'} ${role}`,skills,employers,
    findings:[
      {confidence:'high',text:'Demand is concentrated in fintech and e-commerce, which together account for roughly half of all postings.',support:287},
      {confidence:'high',text:`${names[0]} and ${names[1]} lead, each appearing in more than half of postings.`,support:312},
      {confidence:'medium',text:`Senior-titled roles pay a median of about ${pay(43)}, roughly 1.4× the overall market median.`,support:118},
      {confidence:'medium',text:'Hybrid is the most common work mode at 63%. Fully remote roles are rare at 7%.',support:96},
      {confidence:'low',text:`Roles asking for ${names[7]} may carry a 15–20% pay premium, but the sample is too small to rely on.`,support:23}],
    mustHave: designRole || dataRole ? names.slice(0,4) : ['Java or Python','SQL','REST APIs','AWS'], niceToHave:designRole || dataRole ? names.slice(5) : ['Kafka','Kubernetes','Go'],
    limitations:['Postings are a proxy for demand, not a count of actual hires.','Salary statistics use only the 118 postings that disclose pay. Disclosed pay can differ from undisclosed pay.','Monthly and hourly figures were converted to annual figures. Ranges use their midpoint.','Skills are matched from posting text and can miss synonyms.','Every figure shown here is mock data.'],
  }
}
