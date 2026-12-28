import type { Source, SourceAsset } from "../../api/endpoints/sources";
import { statusLabel } from "../../ui";

type Props = {
  sources: Source[];
  assets: SourceAsset[];
  sourceId: number | null;
  assetId: number | null;
  onChange: (source: number | null, asset: number | null) => void;
};

export function ScopePicker({ sources, assets, sourceId, assetId, onChange }: Props) {
  return (
    <div className="scope-picker">
      <select aria-label="来源" value={sourceId ?? ""} onChange={(event) => onChange(Number(event.target.value) || null, null)}>
        <option value="">全部来源</option>
        {sources.map((source) => (
          <option key={source.id} value={source.id}>{source.source_path}</option>
        ))}
      </select>
      <select aria-label="来源文件" value={assetId ?? ""} onChange={(event) => onChange(sourceId, Number(event.target.value) || null)}>
        <option value="">{sourceId ? "该来源全部文件" : "全部文件"}</option>
        {assets.map((asset) => (
          <option key={asset.id} value={asset.id}>
            {asset.asset_path} · {statusLabel(asset.availability_status)}
          </option>
        ))}
      </select>
    </div>
  );
}
