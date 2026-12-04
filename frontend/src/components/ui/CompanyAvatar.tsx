import { useEffect, useState } from 'react'
import { cn } from '../../lib/utils'

const AVATAR_TONES = [
  'bg-[rgba(104,123,184,0.14)] text-[var(--accent)] border-[rgba(104,123,184,0.26)]',
  'bg-[rgba(75,155,126,0.13)] text-[var(--emerald)] border-[rgba(75,155,126,0.25)]',
  'bg-[rgba(94,132,181,0.13)] text-[var(--info)] border-[rgba(94,132,181,0.25)]',
  'bg-[rgba(196,149,82,0.13)] text-[var(--amber)] border-[rgba(196,149,82,0.25)]',
  'bg-[rgba(194,107,121,0.12)] text-[var(--rose)] border-[rgba(194,107,121,0.24)]',
  'bg-[var(--bg-surface-2)] text-[var(--text-secondary)] border-[var(--border-strong)]',
]

// Provinces, autonomous regions, municipalities, and major prefecture-level cities
// Ordered longest-first so multi-char regions strip cleanly before shorter prefixes.
const CN_GEO_PREFIXES = [
  '内蒙古自治区', '广西壮族自治区', '西藏自治区', '宁夏回族自治区', '新疆维吾尔自治区',
  '香港特别行政区', '澳门特别行政区',
  '黑龙江', '内蒙古', '哈尔滨', '石家庄', '呼和浩特', '乌鲁木齐', '秦皇岛', '张家口', '连云港', '景德镇', '平顶山', '马鞍山', '攀枝花', '防城港', '石河子',
  '北京', '上海', '天津', '重庆', '河北', '山西', '辽宁', '吉林', '江苏', '浙江', '安徽', '福建', '江西', '山东',
  '河南', '湖北', '湖南', '广东', '广西', '海南', '四川', '贵州', '云南', '西藏', '陕西', '甘肃', '青海', '宁夏', '新疆', '台湾', '香港', '澳门',
  '深圳', '广州', '杭州', '成都', '武汉', '南京', '西安', '苏州', '青岛', '济南', '烟台', '厦门', '宁波', '无锡',
  '长沙', '郑州', '合肥', '福州', '大连', '沈阳', '长春', '昆明', '贵阳', '南宁', '海口', '太原', '南昌', '兰州',
  '银川', '西宁', '拉萨', '东莞', '佛山', '珠海', '惠州', '中山', '江门', '汕头', '湛江', '肇庆', '茂名', '清远',
  '嘉兴', '温州', '绍兴', '金华', '台州', '湖州', '衢州', '丽水', '舟山', '常州', '南通', '徐州', '扬州', '盐城',
  '泰州', '镇江', '淮安', '宿迁', '潍坊', '临沂', '济宁', '淄博', '威海', '东营', '泰安', '德州', '聊城', '滨州',
  '菏泽', '日照', '枣庄', '洛阳', '南阳', '新乡', '安阳', '开封', '商丘', '许昌', '襄阳', '宜昌', '荆州', '黄冈',
  '十堰', '孝感', '株洲', '湘潭', '衡阳', '岳阳', '常德', '绵阳', '德阳', '宜宾', '南充', '泸州', '乐山', '泉州',
  '漳州', '莆田', '龙岩', '三明', '宁德', '南平', '芜湖', '蚌埠', '阜阳', '滁州', '安庆', '六安', '宿州', '赣州',
  '九江', '上饶', '宜春', '吉安', '抚州', '唐山', '保定', '廊坊', '沧州', '邯郸', '邢台', '衡水', '承德', '咸阳',
  '宝鸡', '渭南', '榆林', '汉中', '延安', '大庆', '齐齐哈尔', '牡丹江', '鞍山', '抚顺', '锦州', '营口', '桂林', '柳州',
  '北海', '三亚', '遵义', '曲靖', '大理', '玉溪', '包头', '鄂尔多斯', '大同', '运城', '临汾', '长治',
  '中关村', '张江', '前海', '横琴', '滨海', '浦东', '海淀', '朝阳', '南山', '福田', '宝安', '龙岗', '余杭', '西湖', '武侯', '高新',
]

const GENERIC_ORG_PREFIXES = ['中国', '国家', '中华', '中直', '省属', '市属']
const LEGAL_SUFFIX_RE =
  /(有限责任公司|股份有限公司|集团有限公司|有限公司|股份公司|会计师事务所|律师事务所|税务师事务所|资产评估事务所|事务所|集团|科技|网络|信息|数据|智能|电子|软件|技术|控股|实业|投资|咨询|管理|文化|传媒|商业|贸易|机械|化工|医药|生物|汽车|能源|建设|工程|研究院|中心)+$/

function hashName(name: string): number {
  let h = 0
  for (let i = 0; i < name.length; i++) {
    h = (h * 31 + name.charCodeAt(i)) | 0
  }
  return Math.abs(h)
}

export function extractCompanyInitials(name: string): string {
  let clean = (name || '企')
    .replace(/[（(].*?[）)]/g, '')
    .replace(/[【\[].*?[】\]]/g, '')
    .trim()

  if (!clean) return '企'

  // Pure English / Latin brand names
  if (/^[a-zA-Z0-9\s.&-]+$/.test(clean)) {
    const parts = clean.split(/[\s.&-]+/).filter(Boolean)
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase()
    return clean.slice(0, 2).toUpperCase()
  }

  // Strip up to 2 administrative geo prefixes (e.g., "山东省济南市..." or "广东深圳...")
  let stripped = clean
  for (let pass = 0; pass < 2; pass += 1) {
    let matched = false
    for (const prefix of CN_GEO_PREFIXES) {
      if (stripped.startsWith(prefix)) {
        let rest = stripped.slice(prefix.length)
        rest = rest.replace(/^(省|市|区|县|州|盟|旗|新区|高新区|开发区|自贸区)/, '')
        // Only strip if enough meaningful brand characters remain (at least 2 Chinese chars after stripping legal suffixes)
        const coreCandidate = rest.replace(LEGAL_SUFFIX_RE, '').trim()
        if (coreCandidate.length >= 2 || rest.length >= 4) {
          stripped = rest.trim()
          matched = true
          break
        }
      }
    }
    if (!matched) break
  }

  // Strip broad national/generic prefixes like "中国" only when a clear brand name remains (e.g. 中国移动 -> 移动, 中国工商银行 -> 工商)
  for (const gen of GENERIC_ORG_PREFIXES) {
    if (stripped.startsWith(gen)) {
      const rest = stripped.slice(gen.length).trim()
      const coreCandidate = rest.replace(LEGAL_SUFFIX_RE, '').trim()
      if (coreCandidate.length >= 2) {
        stripped = rest
        break
      }
    }
  }

  const brandCore = stripped.replace(LEGAL_SUFFIX_RE, '').trim()
  const finalSource = brandCore.length >= 2 ? brandCore : stripped || clean
  return finalSource.slice(0, 2) || '企'
}

export function CompanyAvatar({
  name,
  logoUrl,
  size = 'md',
  className,
}: {
  name: string
  logoUrl?: string | null
  size?: 'xs' | 'sm' | 'md' | 'lg'
  className?: string
}) {
  const [imgFailed, setImgFailed] = useState(false)

  useEffect(() => {
    setImgFailed(false)
  }, [logoUrl])

  const tone = AVATAR_TONES[hashName(name || '') % AVATAR_TONES.length]
  const initials = extractCompanyInitials(name)
  const dims =
    size === 'xs'
      ? 'h-6 w-6 text-[10px] rounded-md'
      : size === 'sm'
        ? 'h-8 w-8 text-[11px] rounded-lg'
        : size === 'lg'
          ? 'h-11 w-11 text-[14px] rounded-xl'
          : 'h-9 w-9 text-[12px] rounded-xl'

  const cleanLogoUrl = (logoUrl || '').trim()
  if (cleanLogoUrl && !imgFailed) {
    return (
      <div
        className={cn(
          'inline-flex shrink-0 items-center justify-center overflow-hidden border border-[var(--border-subtle)] bg-white/95 p-1 select-none',
          dims,
          className,
        )}
      >
        <img
          src={cleanLogoUrl}
          alt={name}
          loading="lazy"
          decoding="async"
          onError={() => setImgFailed(true)}
          className="h-full w-full object-contain"
        />
      </div>
    )
  }

  return (
    <div
      className={cn(
        'inline-flex shrink-0 items-center justify-center border font-semibold select-none',
        tone,
        dims,
        className,
      )}
    >
      {initials}
    </div>
  )
}
