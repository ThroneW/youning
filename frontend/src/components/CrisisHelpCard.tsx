import { HeartHandshake, Phone } from "lucide-react";
import type { CrisisHelpCard as CrisisHelpCardType } from "../types";

interface Props {
  card: CrisisHelpCardType;
}

export function CrisisHelpCard({ card }: Props) {
  return (
    <div className="mt-3 rounded-2xl border border-[#E6C4AE] bg-[#FDF5EE] p-4 shadow-xs">
      <div className="flex items-start gap-2.5">
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#F5DFD0] text-[#B8633C]">
          <HeartHandshake className="h-4 w-4" />
        </div>
        <div>
          <h4 className="text-sm font-semibold text-[#5E3622]">{card.title}</h4>
          <p className="mt-1 text-xs leading-relaxed text-[#7E5742]">{card.subtitle}</p>
        </div>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        {card.contacts.map((contact) => (
          <div
            key={contact.name}
            className="rounded-xl border border-[#EFE0D3] bg-white/90 px-3 py-2.5"
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-[#3B2E26]">{contact.name}</span>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#F9EAE0] px-2 py-0.5 text-xs font-semibold text-[#B35A32]">
                <Phone className="h-3 w-3" />
                {contact.phone}
              </span>
            </div>
            <p className="mt-1 text-[11px] leading-relaxed text-[#7B6E64]">{contact.desc}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
