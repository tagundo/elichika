// The catalog feeds the original game's picker. It never requests preview models.
typedef void (^ELNativeMVOpen)(int32_t live, int32_t difficulty, int32_t stage,
                               void (^completion)(NSString *error));

static BOOL ELNativeMVCatalogInteger(id value, int32_t minimum) {
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value)==CFBooleanGetTypeID()) return NO;
    double number=[value doubleValue];
    return number>=minimum && number<=INT32_MAX && number==std::floor(number);
}

@interface ELNativeMVCatalogSession : NSObject <NSURLSessionTaskDelegate>
@end

@implementation ELNativeMVCatalogSession
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
        willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
        completionHandler:(void (^)(NSURLRequest *))completionHandler {
    (void)session; (void)task; (void)response; (void)request;
    // Keep the private tools capability on the pinned loopback origin.
    completionHandler(nil);
}
@end

@interface ELNativeMVPanel : UIView <UITableViewDataSource, UITableViewDelegate, UISearchBarDelegate>
@property(nonatomic,copy) ELNativeMVOpen openPicker;
@property(nonatomic,copy) void (^editTimeline)(void);
- (void)displayCatalogAtURL:(NSURL *)url access:(NSString *)access;
@end

@implementation ELNativeMVPanel {
    NSURL *_catalogURL;
    NSString *_access;
    NSURLSession *_session;
    NSURLSessionDataTask *_request;
    NSUInteger _catalogGeneration;
    NSArray<NSDictionary *> *_songs;
    NSArray<NSDictionary *> *_rows;
    NSDictionary *_song;
    NSDictionary *_stage;
    UISearchBar *_search;
    UITableView *_list;
    UILabel *_songTitle, *_status;
    UIButton *_back, *_reload, *_edit, *_open;
    BOOL _opening;
}

- (UIButton *)button:(SEL)action identifier:(NSString *)identifier {
    UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem];
    button.accessibilityIdentifier=identifier;
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    [button.heightAnchor constraintGreaterThanOrEqualToConstant:44].active=YES;
    return button;
}

- (instancetype)initWithFrame:(CGRect)frame {
    self=[super initWithFrame:frame];
    if (!self) return nil;
    self.accessibilityIdentifier=@"elichika.nativeMV";
    self.backgroundColor=UIColor.systemBackgroundColor;
    _back=[self button:@selector(showSongs) identifier:@"elichika.nativeMV.back"];
    _reload=[self button:@selector(reloadCatalog) identifier:@"elichika.nativeMV.reload"];
    _edit=[self button:@selector(openTimeline) identifier:@"elichika.nativeMV.timeline"];
    _open=[self button:@selector(openSelectedStage) identifier:@"elichika.nativeMV.open"];
    _search=[UISearchBar new]; _search.delegate=self; _search.searchBarStyle=UISearchBarStyleMinimal;
    _search.accessibilityIdentifier=@"elichika.nativeMV.search";
    _songTitle=[UILabel new]; _songTitle.numberOfLines=0;
    _songTitle.font=[UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    _songTitle.accessibilityTraits=UIAccessibilityTraitHeader;
    _status=[UILabel new]; _status.numberOfLines=0;
    _status.font=[UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    _status.textColor=UIColor.secondaryLabelColor; _status.hidden=YES;
    _list=[[UITableView alloc] initWithFrame:CGRectZero style:UITableViewStylePlain];
    _list.delegate=self; _list.dataSource=self; _list.keyboardDismissMode=UIScrollViewKeyboardDismissModeOnDrag;
    _list.accessibilityIdentifier=@"elichika.nativeMV.songs";

    UIStackView *actions=[[UIStackView alloc] initWithArrangedSubviews:@[_back,_reload,_edit]];
    actions.distribution=UIStackViewDistributionFillEqually; actions.spacing=8;
    UIStackView *layout=[[UIStackView alloc] initWithArrangedSubviews:@[actions,_search,_songTitle,_status,_list,_open]];
    layout.axis=UILayoutConstraintAxisVertical; layout.spacing=4; layout.translatesAutoresizingMaskIntoConstraints=NO;
    [self addSubview:layout];
    [NSLayoutConstraint activateConstraints:@[
        [layout.topAnchor constraintEqualToAnchor:self.topAnchor constant:4],
        [layout.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:8],
        [layout.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-8],
        [layout.bottomAnchor constraintEqualToAnchor:self.bottomAnchor constant:-4]
    ]];
    [self updateControls];
    return self;
}

- (void)dealloc {
    [_session invalidateAndCancel];
}

- (void)status:(NSString *)message {
    _status.text=message; _status.hidden=!message.length;
}

- (void)updateControls {
    [_back setTitle:ELButtonText(@"Songs",@"곡 목록",@"曲一覧") forState:UIControlStateNormal];
    [_reload setTitle:ELButtonText(@"Reload",@"새로고침",@"再読み込み") forState:UIControlStateNormal];
    [_edit setTitle:ELButtonText(@"Edit timeline",@"타임라인 편집",@"タイムライン編集") forState:UIControlStateNormal];
    [_open setTitle:ELButtonText(@"Open native MV",@"원본 엔진으로 열기",@"ゲームエンジンで開く") forState:UIControlStateNormal];
    _search.placeholder=ELButtonText(@"Search songs",@"곡 검색",@"曲を検索");
    _back.hidden=_song==nil; _back.enabled=!_opening;
    _search.hidden=_song!=nil; _songTitle.hidden=_song==nil;
    _songTitle.text=_song[@"title"];
    _reload.hidden=_song!=nil; _reload.enabled=_catalogURL && !_request && !_opening;
    _edit.enabled=!_opening;
    _open.enabled=_stage!=nil && !_opening;
    _open.hidden=_song==nil;
    _list.userInteractionEnabled=!_opening;
}

- (void)updateRows {
    if (_song) _rows=_song[@"variants"];
    else {
        NSString *query=[_search.text stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
        if (query.length) {
            NSMutableArray *matching=[NSMutableArray array];
            for (NSDictionary *song in _songs)
                if ([song[@"title"] localizedStandardContainsString:query]) [matching addObject:song];
            _rows=matching;
        } else _rows=_songs;
        if (_songs.count) [self status:_rows.count ? nil : ELButtonText(@"No songs match your search.",
            @"검색에 맞는 곡이 없습니다.",@"検索に一致する曲がありません。")];
    }
    [_list reloadData]; [self updateControls];
}

- (void)displayCatalogAtURL:(NSURL *)url access:(NSString *)access {
    if ((_catalogURL==url || [_catalogURL isEqual:url]) && (_access==access || [_access isEqualToString:access])) {
        [self updateControls]; return;
    }
    _catalogURL=url; _access=[access copy];
    [self reloadCatalog];
}

- (void)reloadCatalog {
    NSUInteger generation=++_catalogGeneration;
    [_request cancel]; _request=nil;
    _song=nil; _stage=nil; _songs=nil; [self updateRows];
    if (!_catalogURL || _access.length<32) {
        [self status:ELButtonText(@"The local MV catalog is unavailable.",@"로컬 MV 목록을 열 수 없습니다.",@"ローカルMV一覧を表示できません。")];
        return;
    }
    if (!_session) {
        NSURLSessionConfiguration *configuration=NSURLSessionConfiguration.ephemeralSessionConfiguration;
        configuration.HTTPCookieStorage=nil; configuration.HTTPShouldSetCookies=NO;
        configuration.timeoutIntervalForRequest=20; configuration.timeoutIntervalForResource=30;
        _session=[NSURLSession sessionWithConfiguration:configuration delegate:[ELNativeMVCatalogSession new] delegateQueue:nil];
    }
    [self status:ELButtonText(@"Loading songs…",@"곡 목록 불러오는 중…",@"曲一覧を読み込み中…")];
    NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:_catalogURL cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:20];
    [request setValue:[@"Bearer " stringByAppendingString:_access] forHTTPHeaderField:@"Authorization"];
    [request setValue:@"application/json" forHTTPHeaderField:@"Accept"];
    __weak ELNativeMVPanel *weakSelf=self;
    _request=[_session dataTaskWithRequest:request completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        NSHTTPURLResponse *http=[response isKindOfClass:NSHTTPURLResponse.class] ? (NSHTTPURLResponse *)response : nil;
        NSDictionary *payload=nil;
        if (!error && http.statusCode==200 && [response.URL isEqual:request.URL] &&
            data.length>0 && data.length<=2*1024*1024) {
            id parsed=[NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
            if ([parsed isKindOfClass:NSDictionary.class]) payload=parsed;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            ELNativeMVPanel *strongSelf=weakSelf;
            if (!strongSelf || strongSelf->_catalogGeneration!=generation) return;
            strongSelf->_request=nil;
            [strongSelf receiveCatalog:payload];
        });
    }];
    [_request resume];
    [self updateControls];
}

- (void)receiveCatalog:(NSDictionary *)payload {
    NSArray *songs=payload[@"songs"];
    if (![songs isKindOfClass:NSArray.class]) {
        [self status:ELButtonText(@"Could not load the MV catalog. Reload to try again.",
            @"MV 목록을 불러오지 못했습니다. 새로고침으로 다시 시도하세요.",@"MV一覧を読み込めませんでした。再読み込みしてください。")];
        [self updateControls]; return;
    }
    NSMutableArray *available=[NSMutableArray array];
    for (id item in songs) {
        if (![item isKindOfClass:NSDictionary.class] || !ELNativeMVCatalogInteger(item[@"id"],1) ||
            ![item[@"title"] isKindOfClass:NSString.class] || ![item[@"variants"] isKindOfClass:NSArray.class]) continue;
        NSMutableArray *stages=[NSMutableArray array];
        for (id variant in item[@"variants"]) {
            if (![variant isKindOfClass:NSDictionary.class] || ![variant[@"source"] isEqual:@"mv"] ||
                !ELNativeMVCatalogInteger(variant[@"nativeDifficultyId"],1) ||
                !ELNativeMVCatalogInteger(variant[@"pickerStageId"],0) ||
                ![variant[@"label"] isKindOfClass:NSString.class]) continue;
            [stages addObject:variant];
        }
        if (stages.count) [available addObject:@{@"id":item[@"id"],@"title":item[@"title"],@"variants":stages}];
    }
    _songs=available;
    [self status:_songs.count ? nil : ELButtonText(@"No native MVs were found.",@"원본 엔진으로 열 수 있는 MV가 없습니다.",@"ゲームエンジンで開けるMVが見つかりません。")];
    [self updateRows];
}

- (void)showSongs {
    _song=nil; _stage=nil; [self status:nil]; [self updateRows];
}

- (void)openTimeline {
    [self endEditing:YES];
    if (self.editTimeline) self.editTimeline();
}

- (void)openSelectedStage {
    if (!_song || !_stage || _opening || !self.openPicker) return;
    _opening=YES;
    [self status:ELButtonText(@"Opening the game’s MV picker…",@"게임의 MV 선택 화면 여는 중…",@"ゲームのMV選択を開いています…")];
    [self updateControls];
    __weak ELNativeMVPanel *weakSelf=self;
    self.openPicker([_song[@"id"] intValue],[_stage[@"nativeDifficultyId"] intValue],[_stage[@"pickerStageId"] intValue],
        ^(NSString *error) {
            ELNativeMVPanel *strongSelf=weakSelf;
            if (!strongSelf) return;
            strongSelf->_opening=NO;
            [strongSelf status:error];
            [strongSelf updateControls];
        });
}

- (void)searchBar:(UISearchBar *)searchBar textDidChange:(NSString *)text {
    (void)searchBar; (void)text; [self updateRows];
}

- (NSInteger)tableView:(UITableView *)table numberOfRowsInSection:(NSInteger)section {
    (void)table; (void)section; return _rows.count;
}

- (UITableViewCell *)tableView:(UITableView *)table cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    UITableViewCell *cell=[table dequeueReusableCellWithIdentifier:@"nativeMV"];
    if (!cell) cell=[[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:@"nativeMV"];
    NSDictionary *value=_rows[indexPath.row];
    cell.textLabel.text=_song ? value[@"label"] : value[@"title"];
    cell.textLabel.numberOfLines=2;
    cell.detailTextLabel.text=nil;
    if (_song) {
        for (NSDictionary *stage in _rows) {
            if (stage!=value && [stage[@"label"] isEqual:value[@"label"]]) {
                cell.detailTextLabel.text=[NSString stringWithFormat:ELButtonText(@"Stage option %ld",
                    @"스테이지 선택지 %ld",@"ステージ候補 %ld"),(long)indexPath.row+1];
                break;
            }
        }
    }
    BOOL selected=_song && value==_stage;
    if (selected) cell.accessibilityTraits|=UIAccessibilityTraitSelected;
    else cell.accessibilityTraits&=~UIAccessibilityTraitSelected;
    cell.accessoryType=_song ? (selected ? UITableViewCellAccessoryCheckmark : UITableViewCellAccessoryNone)
        : UITableViewCellAccessoryDisclosureIndicator;
    return cell;
}

- (void)tableView:(UITableView *)table didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [table deselectRowAtIndexPath:indexPath animated:YES];
    if (_opening || (NSUInteger)indexPath.row>=_rows.count) return;
    [self endEditing:YES];
    [self status:nil];
    if (_song) _stage=_rows[indexPath.row];
    else { _song=_rows[indexPath.row]; _stage=nil; }
    [self updateRows];
    if (!_stage) [table setContentOffset:CGPointZero animated:NO];
}
@end
