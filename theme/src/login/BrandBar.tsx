import { useState } from "react";
import type { KcContext } from "./KcContext";
import { getHospitalLogoUrl } from "./branding";
import xeleraitLogoPlate from "./assets/xelerait-logo.png";
import xeleraitLogoMark from "./assets/xelerait-logo-mark.png";

type Props = {
    kcContext: KcContext;
    /** Use white plate on navy hero; mark on light card */
    variant: "hero" | "card";
};

export function BrandBar(props: Props) {
    const { kcContext, variant } = props;
    const hospitalLogoUrl = getHospitalLogoUrl(kcContext);
    const [hospitalOk, setHospitalOk] = useState(Boolean(hospitalLogoUrl));
    const hospitalName = kcContext.realm.displayName || kcContext.realm.name;
    const xeleraitSrc = variant === "hero" ? xeleraitLogoPlate : xeleraitLogoMark;

    return (
        <div className={`xa-brand-bar xa-brand-bar--${variant}`}>
            {hospitalOk && hospitalLogoUrl ? (
                <>
                    <img
                        className="xa-hospital-logo"
                        src={hospitalLogoUrl}
                        alt={hospitalName}
                        onError={() => setHospitalOk(false)}
                    />
                    <span className="xa-brand-divider" aria-hidden />
                </>
            ) : (
                hospitalName &&
                hospitalName.toLowerCase() !== "xelerait" && (
                    <>
                        <span className="xa-hospital-name">{hospitalName}</span>
                        <span className="xa-brand-divider" aria-hidden />
                    </>
                )
            )}
            <img className={variant === "hero" ? "xa-logo" : "xa-card-logo"} src={xeleraitSrc} alt="XelerAIT" />
        </div>
    );
}
