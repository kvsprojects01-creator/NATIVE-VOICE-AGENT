import { Link } from 'react-router-dom'
import { BRAND_NAME, SUPPORT_EMAIL } from '../brand'
import { Card, PageHeader } from '../components/ui'

const FAQ: [string, string][] = [
  ['How is calling charged?', 'Per connected minute from your credit balance: Standard ₹5/min, Premium ₹6.8/min. Unanswered calls are free. 1 credit = ₹1 and credits never expire.'],
  ['What languages can employees speak?', 'Hindi, Telugu, Tamil, Kannada, Malayalam, Marathi and English. Pick a main language when hiring; the voice list shows who speaks it best.'],
  ['What happens when I change a script?', 'Edits save as a draft. Live calls keep using the published version until you press Publish. You can restore any earlier version.'],
  ['How do retries work?', 'In a campaign, people who don\'t pick up are retried up to your "tries per contact", spaced by your gap, and only inside calling hours.'],
  ['Do I need my own number?', 'No — calls go out on a shared line until you get a business number (₹649/month) under Numbers.'],
  ['How fast are instant leads called?', 'Usually within 30 seconds of the lead arriving at the intake URL, if it is within calling hours.'],
]

export default function Help() {
  return (
    <>
      <PageHeader title="Help" sub={`Answers to common questions about ${BRAND_NAME}.`} />
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <Card title="Questions" className="lg:col-span-2" pad={false}>
          <div className="divide-y divide-border">
            {FAQ.map(([q, a]) => (
              <details key={q} className="group px-4 py-3">
                <summary className="cursor-pointer list-none font-medium text-ink marker:hidden after:float-right after:text-faint after:content-['+'] group-open:after:content-['−']">{q}</summary>
                <p className="mt-2 text-[13px] text-ink-2">{a}</p>
              </details>
            ))}
          </div>
        </Card>
        <Card title="Get started">
          <ol className="list-decimal space-y-2 pl-5 text-[13px] text-ink-2">
            <li><Link className="text-brand hover:underline" to="/employees/new">Hire an employee</Link> and describe the job.</li>
            <li>Test them in the <b>Test</b> tab — chat, web call, or call your phone.</li>
            <li>Publish, then <Link className="text-brand hover:underline" to="/campaigns/new">start a campaign</Link> or connect a lead source.</li>
            <li>Watch results in <Link className="text-brand hover:underline" to="/leads">Leads</Link>.</li>
          </ol>
          <p className="mt-4 text-[13px] text-muted-foreground">Still stuck? Email <a className="text-brand hover:underline" href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>.</p>
        </Card>
      </div>
    </>
  )
}
