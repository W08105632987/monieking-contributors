import { Reveal } from '@/components/ui/Reveal'
import { CoopBanner, useCoopBannerShown } from '@/features/coop/DashboardCard'
import { GroupsBanner, useGroupsBannerShown } from '@/features/groups/DashboardCard'

const SHADOW = 'flex drop-shadow-[0_6px_10px_rgba(20,83,45,0.14)]'   // flex: the banner inside stretches to the taller of the two, so both are always the same height

/**
 * The Cooperative and Groups banners under the wallet card.
 * One of them showing: a full-width banner. Both showing: two tiles side by side, the two facing top corners pressed in.
 * The row eases in once the answers arrive, so the page below slides down gently instead of jumping.
 */
export function FeatureBanners({ groupsOnly = false }: { groupsOnly?: boolean } = {}) {
  const coopAvail = useCoopBannerShown()
  const coop = coopAvail && !groupsOnly
  const groups = useGroupsBannerShown()
  const both = coop && groups
  return (
    <Reveal show={coop || groups}>
      <div className="mb-4">
        {both ? (
          <div className="grid grid-cols-2 items-stretch gap-3">
            <div className={SHADOW}><CoopBanner compact edge="left" /></div>
            <div className={SHADOW}><GroupsBanner compact edge="right" /></div>
          </div>
        ) : coop ? <CoopBanner /> : <GroupsBanner />}
      </div>
    </Reveal>
  )
}
