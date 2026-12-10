package assetdata

// GLPreviewPack describes one original song-preview pack within a larger JP
// metapack. The GL catalog assigns a separate name to that exact byte range.
type GLPreviewPack struct {
	Name, Original, Metapack, SHA256 string
	Offset, Size, MetapackSize       int
}

var glPreviewPacks = [...]GLPreviewPack{
	{Name: "gls3aw", Original: "fwiy9h", Metapack: "dh50wv", Offset: 1567225, Size: 538144, MetapackSize: 9502709, SHA256: "2075b1d02708b111cc8837d91bc234142ff1b9bfbcdc8da4146174dcb93ebdc4"},
	{Name: "gls3ac", Original: "yqdumj", Metapack: "krsoa6", Offset: 7711718, Size: 9664, MetapackSize: 10468526, SHA256: "6fab5570b40b5f7b745ea6ed7f0ba61edb704a3945d0ad1d4bedea2ab29db4c5"},
}

func GLPreviewPacks() []GLPreviewPack { return append([]GLPreviewPack(nil), glPreviewPacks[:]...) }

func FindGLPreviewPack(name string) (GLPreviewPack, bool) {
	for _, pack := range glPreviewPacks {
		if pack.Name == name {
			return pack, true
		}
	}
	return GLPreviewPack{}, false
}
