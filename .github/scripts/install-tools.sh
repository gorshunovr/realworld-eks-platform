#!/usr/bin/env bash
# Usage: install-tools.sh <tool>...
# Downloads pinned releases, checks their sha256 and adds them to PATH (Linux runners).
# Upgrading: change the version and copy the new hashes from the release's checksum file.
set -euo pipefail
bin=${TOOLS_DIR:-$HOME/.local/rwp-tools}
mkdir -p "$bin"
arch=$(uname -m)
gh=https://github.com

# fetch <url> <sha256> <path of the binary inside the archive, or - for a bare binary> <name>
fetch() {
  local tmp
  tmp=$(mktemp -d)
  curl -fsSL --retry 3 -o "$tmp/dl" "$1"
  echo "$2  $tmp/dl" | sha256sum -c --quiet -
  case $1 in
    *.zip) unzip -q "$tmp/dl" -d "$tmp/x" ;;
    *.tar.gz) mkdir "$tmp/x" && tar -xzf "$tmp/dl" -C "$tmp/x" ;;
  esac
  if [ "$3" = - ]; then
    install -m 755 "$tmp/dl" "$bin/$4"
  else
    install -m 755 "$tmp/x/$3" "$bin/$4"
  fi
  rm -rf "$tmp"
}

for tool in "$@"; do
  case $tool-$arch in
    trivy-x86_64) fetch $gh/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz \
      c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6 trivy trivy ;;
    trivy-aarch64) fetch $gh/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-ARM64.tar.gz \
      fd74c0251b136a68532f1cdbe38c3a52c2da1b4f11b0b81f643babfbc36ca595 trivy trivy ;;
    cosign-x86_64) fetch $gh/sigstore/cosign/releases/download/v3.1.7/cosign-linux-amd64 \
      51c91de4d1a42872db0067b48518175e8cb08f6c1d53c21bdc8cb1c552f53afe - cosign ;;
    cosign-aarch64) fetch $gh/sigstore/cosign/releases/download/v3.1.7/cosign-linux-arm64 \
      c84ae4e7cf6e53144927a255cc74f160d737d916332d2e78eec681ec33b90977 - cosign ;;
    helm-x86_64) fetch https://get.helm.sh/helm-v4.3.3-linux-amd64.tar.gz \
      6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656 linux-amd64/helm helm ;;
    yq-x86_64) fetch $gh/mikefarah/yq/releases/download/v4.55.1/yq_linux_amd64 \
      6e92be74575f4a03255b0aff9f7fcba37071a26c955387d4f62ca21ed4e190e9 - yq ;;
    kubeconform-x86_64) fetch $gh/yannh/kubeconform/releases/download/v0.8.0/kubeconform-linux-amd64.tar.gz \
      9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883 kubeconform kubeconform ;;
    kyverno-x86_64) fetch $gh/kyverno/kyverno/releases/download/v1.20.0/kyverno-cli_v1.20.0_linux_x86_64.tar.gz \
      06b8f3ca7b5626473be8fb4d343ad54ab84e317142766f72420e7d44b80942e2 kyverno kyverno ;;
    tflint-x86_64) fetch $gh/terraform-linters/tflint/releases/download/v0.66.0/tflint_linux_amd64.zip \
      22be11cadc25cd02401e94c0ccc91aa63467debb8485c2a755d98f4c0a9d1e2e tflint tflint ;;
    actionlint-x86_64) fetch $gh/rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz \
      8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 actionlint actionlint ;;
    hurl-x86_64) fetch $gh/Orange-OpenSource/hurl/releases/download/8.1.0/hurl-8.1.0-x86_64-unknown-linux-gnu.tar.gz \
      b497e7ab328100c507f1f3323ebe7cc5990d831ae4f9473b74d40b02971da4ca hurl-8.1.0-x86_64-unknown-linux-gnu/bin/hurl hurl ;;
    k6-x86_64) fetch $gh/grafana/k6/releases/download/v2.4.0/k6-v2.4.0-linux-amd64.tar.gz \
      5a5ecf23529ccf93135bc7e5b0c1cd5126ecf5f2672e22eed1556a0ab74abb87 k6-v2.4.0-linux-amd64/k6 k6 ;;
    *) echo "no pinned $tool for $arch" >&2; exit 1 ;;
  esac
done

echo "$bin" >>"${GITHUB_PATH:-/dev/null}"
