
# 20250917 - Notes on first uploads, etc:
In the directory lmedia:
clip_images/*.gif, *.mp4, *.webm files are the small sample video clips. Choose *.mp4 for sample clips.
clips/* are the fullsize files being sold
all_by_file_name_complete_files_files/* are the thumbnails for each file


# Loyalfans uploader for Tracy Dunivan

- use playwright & either JS or Python.

# General process for uploading clips4sale clips:

1) Login

<button _ngcontent-ng-c643167333="" class="btn btn-link"> Sign in with a verified account </button>
Username:
<input _ngcontent-ng-c1696590408="" name="username" required="" placeholder=" " autocomplete="rutjfkde" type="email" class="ng-pristine ng-invalid ng-touched">
Password:
<input _ngcontent-ng-c1696590408="" minlength="6" name="password" required="" type="password" placeholder=" " autocomplete="rutjfkde" class="ng-pristine ng-invalid ng-touched">

click login:
<button _ngcontent-ng-c1696590408="" type="submit" class="btn btn-big btn-primary"> Log in </button>

2) click on Video Store Link:
    <a _ngcontent-ng-c2427319574="" routerlink="/store" routerlinkactive="lf-videostore active" placement="bottom" class="lf-videostore-outline ng-star-inserted" href="/store"></a>

3) click on NEW VIDEO link:
   <button _ngcontent-ng-c815575426="" class="btn btn-gray"><i _ngcontent-ng-c815575426="" class="lf-plus-outline"></i><span _ngcontent-ng-c815575426="">New Video</span></button>

Enter following:
Video Title in:
<textarea _ngcontent-ng-c4283048514="" rows="1" maxlength="150" cdktextareaautosize="" cdkautosizeminrows="1" cdkautosizemaxrows="10" placeholder=" " class="cdk-textarea-autosize auto-size ng-pristine ng-valid ng-touched" style="min-height: 20px; max-height: 200px; height: 20px;"></textarea>
<label _ngcontent-ng-c4283048514="">Video title *</label>

Video Description in:

<div _ngcontent-ng-c4283048514="" class="field-wrapper"><textarea _ngcontent-ng-c4283048514="" autocomplete="off" rows="4" cdktextareaautosize="" cdkautosizeminrows="2" cdkautosizemaxrows="10" placeholder=" " maxlength="2000" class="cdk-textarea-autosize auto-size ng-pristine ng-valid ng-touched" style="min-height: 40px; max-height: 200px; height: 80px;"></textarea><!----><label _ngcontent-ng-c4283048514="">Video description *</label><div _ngcontent-ng-c4283048514="" class="field-actions"><div _ngcontent-ng-c4283048514="" class="field-actions"><app-emoticons-component _ngcontent-ng-c4283048514="" prefix="lf" class="emoticons-component"><!----><i class="lf-smile ng-star-inserted"></i><!----><!----><!----><!----></app-emoticons-component><!----></div></div><span _ngcontent-ng-c4283048514="" class="text-countdown"> 2000 characters left </span><!----></div>

Click on Upload video, or drop file into:

<div _ngcontent-ng-c4283048514="" class="upload-actions ng-star-inserted"><label _ngcontent-ng-c4283048514="" class="file-upload"><i _ngcontent-ng-c4283048514="" class="lf-plus"></i><span _ngcontent-ng-c4283048514="">Upload Video</span><input _ngcontent-ng-c4283048514="" type="file" ng2fileselect="" accept="video/mp4,video/x-m4v,video/*"></label></div>

Add a Tag, for instance, C4S:

<div _ngcontent-ng-c4283048514="" class="field-wrapper"><input _ngcontent-ng-c4283048514="" type="text" placeholder=" " class="ng-pristine ng-valid ng-touched"><label _ngcontent-ng-c4283048514="">Add tag</label><div _ngcontent-ng-c4283048514="" class="field-actions"><button _ngcontent-ng-c4283048514=""> Add </button></div></div>

Set Price:

<div _ngcontent-ng-c4283048514="" class="field-wrapper with-prefix"><i _ngcontent-ng-c4283048514="" class="prefix lf-dollar"></i><input _ngcontent-ng-c4283048514="" type="text" class="ng-pristine ng-valid ng-touched"><label _ngcontent-ng-c4283048514="" class="fixed-float"> Price: </label><!----></div>

Click on upload file and choose file.
Upload
Find preview video clip: Upload Custom Preview.
Choose Your Cover

POST TO VIDEO STORE
<mat-dialog-actions _ngcontent-ng-c3864159815="" class="mat-mdc-dialog-actions mdc-dialog__actions"><button _ngcontent-ng-c3864159815="" class="btn btn-primary btn-big btn-full btn-radius"><span _ngcontent-ng-c3864159815="" class="ng-star-inserted">Post to Video Store</span><!----></button></mat-dialog-actions>



# Getting information from the c4s file:

HTML File is in: 
./html/all_by_file_name_complete_files.html
There's a form at the top.
For each clip entry in the file:
Read fields from table.
Put fields into ?sqlite? database.

## Important fields from c4s file:

Clip Image - IMG SRC
Details
    Added  - MM/DD/YY h:m AM/PM
    Category - \w+\s+
    Price - $ FLOAT USD
    Time - INT Mins
    Size - INT Mb/Gb
    Format - \w+
    Resolution - INTxINT
Clip
    Title (\w+\s+)+
    ID - INT
    Filename - FILENAME
    Image - FILENAME
